"""One answer to "which time zone is this trainer in?" for notifications and the daily loop.

Order: the trainer's stored zone, then the server's `TZ` environment variable when it names a valid
IANA zone, then Europe/London.
"""
from __future__ import annotations

import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from models import UserSetting

TIME_ZONE_KEY = "time_zone"
FALLBACK_TIME_ZONE = "Europe/London"


def parse_zone(name) -> ZoneInfo | None:
    """The zone for an IANA name, or None when it is not a valid one."""
    if not isinstance(name, str) or not name.strip() or len(name) > 64:
        return None
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def default_zone() -> ZoneInfo:
    """The server's `TZ` when valid, otherwise Europe/London."""
    return parse_zone(os.getenv("TZ", "")) or ZoneInfo(FALLBACK_TIME_ZONE)


def user_zone(db: Session, user_id: int) -> ZoneInfo:
    row = db.query(UserSetting).filter(UserSetting.user_id == user_id, UserSetting.key == TIME_ZONE_KEY).first()
    return parse_zone(row.value if row else None) or default_zone()
