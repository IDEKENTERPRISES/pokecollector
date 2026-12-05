"""Allowed ranges for the server-wide sync schedule settings."""

FULL_SYNC_KEY = "full_sync_interval_days"
PRICE_SYNC_KEY = "price_sync_interval_minutes"

# key: (minimum, maximum, default). The Settings page offers 1-30 days and 60-1440 minutes;
# the price default is 30 minutes.
SYNC_INTERVAL_LIMITS = {
    FULL_SYNC_KEY: (1, 30, 5),
    PRICE_SYNC_KEY: (15, 1440, 30),
}


def parse_sync_interval(key: str, value) -> int:
    """The value as a whole number inside the allowed range, else ValueError."""
    minimum, maximum, _default = SYNC_INTERVAL_LIMITS[key]
    message = f"{key} must be a whole number from {minimum} to {maximum}"
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ValueError(message) from None
    if not minimum <= number <= maximum:
        raise ValueError(message)
    return number


def clamp_sync_interval(key: str, value) -> int:
    """A usable interval for a stored value: nearest limit when out of range, default when unreadable."""
    minimum, maximum, default = SYNC_INTERVAL_LIMITS[key]
    try:
        number = int(str(value).strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, number))
