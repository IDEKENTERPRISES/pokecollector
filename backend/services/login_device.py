"""A "this browser has signed in to this account before" cookie.

The login throttle counts failed passwords per username, which anybody who knows a username
can add to. A browser holding this cookie is counted on its own instead
(services/login_throttle.py).

The cookie is not a credential: it never signs anybody in, and the password is still checked.
It holds a random device id and an expiry, signed with the server secret for one username.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from services.auth import secret_fingerprint

COOKIE_PREFIX = "pc_device_"
COOKIE_PATH = "/api/auth/login"
LIFETIME_SECONDS = 180 * 24 * 60 * 60


def cookie_name(username: str) -> str:
    """One cookie per account, so several people can share a browser."""
    return COOKIE_PREFIX + hashlib.sha256(username.encode("utf-8")).hexdigest()[:16]


def _signature(username: str, device_id: str, expires: str) -> str:
    return secret_fingerprint("login-device", f"{username}\0{device_id}\0{expires}")


def issue(username: str, device_id: str | None = None, now: float | None = None) -> str:
    device_id = device_id or secrets.token_hex(16)
    expires = str(int((time.time() if now is None else now) + LIFETIME_SECONDS))
    return f"{device_id}.{expires}.{_signature(username, device_id, expires)}"


def read(value: str | None, username: str, now: float | None = None) -> str | None:
    """The device id when ``value`` is an unexpired cookie for ``username``, else None."""
    parts = (value or "").split(".")
    if len(parts) != 3:
        return None
    device_id, expires, signature = parts
    if not hmac.compare_digest(signature.encode(), _signature(username, device_id, expires).encode()):
        return None
    if int(expires) <= (time.time() if now is None else now):
        return None
    return device_id


def known_device(request, username: str) -> str | None:
    return read(request.cookies.get(cookie_name(username)), username)


def remember(response, request, username: str, device_id: str | None = None) -> None:
    """Set the cookie after a successful sign-in."""
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    response.set_cookie(
        cookie_name(username),
        issue(username, device_id),
        max_age=LIFETIME_SECONDS,
        path=COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https" or forwarded == "https",
    )
