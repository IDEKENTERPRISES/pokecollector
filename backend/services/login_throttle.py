"""Throttle failed logins by client address and by username.

Only failures count, so a household sharing one address is not locked out by its own
successful logins. The limits slow guessing without letting one client lock somebody else out:

* per client address: slows password guessing from one machine;
* per client address and username: caps what one address can add to a username's shared
  counter, so it cannot fill that counter by itself;
* per username (across addresses): slows guessing spread over many machines;
* known devices (see services/login_device.py) skip the two username limits and are counted
  on their own, so other people's failures do not stop a device that has signed in before.

An IPv6 client is counted by its /64, the block one connection normally gets.

State is in memory and per process. That is enough for the default single-worker
deployment; a restart clears it.
"""

from __future__ import annotations

import ipaddress
import threading
import time
from collections import defaultdict, deque
from typing import Callable

IP_MAX_FAILURES = 10
IP_WINDOW_SECONDS = 5 * 60
PAIR_MAX_FAILURES = 10
DEVICE_MAX_FAILURES = 10
# Three times PAIR_MAX_FAILURES, so it takes at least three addresses to reach it.
USER_MAX_FAILURES = 30
USER_WINDOW_SECONDS = 15 * 60
_MAX_TRACKED_KEYS = 10_000


def _address_key(ip: str) -> str:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


class LoginThrottle:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        pair_max_failures: int | None = PAIR_MAX_FAILURES,
    ) -> None:
        self._clock = clock
        self._pair_max = pair_max_failures
        self._lock = threading.Lock()
        self._ip_failures: dict[str, deque[float]] = defaultdict(deque)
        self._pair_failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._user_failures: dict[str, deque[float]] = defaultdict(deque)
        self._device_failures: dict[str, deque[float]] = defaultdict(deque)

    @staticmethod
    def _user_key(username: str) -> str:
        return (username or "").strip().lower()

    def _stores(self):
        return (
            (self._ip_failures, IP_WINDOW_SECONDS),
            (self._pair_failures, USER_WINDOW_SECONDS),
            (self._user_failures, USER_WINDOW_SECONDS),
            (self._device_failures, USER_WINDOW_SECONDS),
        )

    def _recent(self, store: dict, key, window: int) -> deque[float]:
        entries = store[key]
        cutoff = self._clock() - window
        while entries and entries[0] <= cutoff:
            entries.popleft()
        if not entries:
            store.pop(key, None)
        return entries

    def retry_after(self, ip: str, username: str, device_id: str | None = None) -> int:
        """Seconds until another attempt is allowed, or 0 when not throttled.

        ``device_id`` must come from a verified known-device cookie for this username."""
        now = self._clock()
        address = _address_key(ip)
        user_key = self._user_key(username)
        limits = [(self._ip_failures, address, IP_MAX_FAILURES, IP_WINDOW_SECONDS)]
        if device_id:
            limits.append((self._device_failures, device_id, DEVICE_MAX_FAILURES, USER_WINDOW_SECONDS))
        else:
            if self._pair_max is not None:
                limits.append((self._pair_failures, (address, user_key), self._pair_max, USER_WINDOW_SECONDS))
            limits.append((self._user_failures, user_key, USER_MAX_FAILURES, USER_WINDOW_SECONDS))
        waits = []
        with self._lock:
            for store, key, maximum, window in limits:
                entries = self._recent(store, key, window)
                if len(entries) >= maximum:
                    waits.append(entries[0] + window - now)
        return max(1, int(max(waits) + 0.999)) if waits else 0

    def record_failure(self, ip: str, username: str, device_id: str | None = None) -> None:
        now = self._clock()
        address = _address_key(ip)
        user_key = self._user_key(username)
        with self._lock:
            self._ip_failures[address].append(now)
            if device_id:
                self._device_failures[device_id].append(now)
            else:
                self._pair_failures[(address, user_key)].append(now)
                self._user_failures[user_key].append(now)
            if any(len(store) > _MAX_TRACKED_KEYS for store, _ in self._stores()):
                self._prune_locked()

    def record_success(self, username: str, ip: str | None = None, device_id: str | None = None) -> None:
        user_key = self._user_key(username)
        with self._lock:
            if device_id:
                # A known device never adds to the shared counters, so it does not reset them either.
                self._device_failures.pop(device_id, None)
                return
            self._user_failures.pop(user_key, None)
            if ip is not None:
                self._pair_failures.pop((_address_key(ip), user_key), None)

    def _prune_locked(self) -> None:
        for store, window in self._stores():
            for key in list(store):
                self._recent(store, key, window)

    def reset(self) -> None:
        with self._lock:
            for store, _ in self._stores():
                store.clear()


login_throttle = LoginThrottle()
