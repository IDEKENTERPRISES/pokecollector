"""Daily check-in: the server records today (its own clock, the trainer's stored time zone) as a day the app was opened."""
import datetime
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import UserDailyActivity, UserSetting
from services import time_zone as zones

logger = logging.getLogger(__name__)

TIME_ZONE_KEY = zones.TIME_ZONE_KEY
DEFAULT_TIME_ZONE = zones.FALLBACK_TIME_ZONE


class CheckinError(ValueError):
    """The check-in payload was invalid."""


def validate_time_zone(name) -> ZoneInfo:
    if not isinstance(name, str) or not name.strip() or len(name) > 64:
        raise CheckinError("time_zone must be an IANA time zone name")
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise CheckinError("time_zone must be an IANA time zone name")


def record_checkin(
    db: Session, user_id: int, time_zone=None, now: datetime.datetime | None = None
) -> dict:
    """Count today, by the server's clock in the trainer's stored time zone, as a day the app was opened.

    The client never picks the day. `time_zone` is only a first-time suggestion (the device's zone):
    it is stored when the trainer has none yet and never overwrites a stored zone."""
    now = now or datetime.datetime.utcnow()
    setting = db.query(UserSetting).filter(
        UserSetting.user_id == user_id, UserSetting.key == TIME_ZONE_KEY
    ).first()
    if setting is None:
        try:
            suggested = validate_time_zone(time_zone).key
        except CheckinError:
            suggested = zones.default_zone().key
        zone = ZoneInfo(suggested)
        try:
            with db.begin_nested():
                db.add(UserSetting(user_id=user_id, key=TIME_ZONE_KEY, value=suggested))
        except IntegrityError:
            # A simultaneous first check-in stored a zone first; that one wins.
            winner = db.query(UserSetting).filter(
                UserSetting.user_id == user_id, UserSetting.key == TIME_ZONE_KEY).first()
            try:
                zone = validate_time_zone(winner.value if winner else suggested)
            except CheckinError:
                zone = zones.default_zone()
    else:
        try:
            zone = validate_time_zone(setting.value)
        except CheckinError:
            zone = zones.default_zone()
    today_local = now.replace(tzinfo=datetime.timezone.utc).astimezone(zone).date()

    def find_row():
        return db.query(UserDailyActivity).filter(
            UserDailyActivity.user_id == user_id, UserDailyActivity.local_date == today_local
        ).first()

    row = find_row()
    if row is None:
        try:
            with db.begin_nested():
                db.add(UserDailyActivity(
                    user_id=user_id, local_date=today_local, first_seen_at=now, last_seen_at=now,
                    opens=1, offline=False, data={},
                ))
        except IntegrityError:
            # A simultaneous check-in created today's row first: count this open on it.
            row = find_row()
    if row is not None:
        row.opens = (row.opens or 0) + 1
        row.last_seen_at = now
    db.flush()
    days_recorded = db.query(UserDailyActivity).filter(UserDailyActivity.user_id == user_id).count()
    db.commit()
    return {"local_date": today_local.isoformat(), "days_recorded": days_recorded}
