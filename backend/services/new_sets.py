"""Which newly detected sets each trainer has not seen yet.

`sets.is_new` marks a set the sync found for the first time and is shared by everyone, so no
request may clear it. What a trainer has dismissed is stored in that trainer's own settings.
A set detected before an account existed is not new to that account.
"""
import datetime
import json

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from models import Set, User, UserSetting

SEEN_SETS_KEY = "seen_new_sets"
NEW_SET_WINDOW_DAYS = 60  # a set stays "new" this long after it was detected


def _setting_row(db: Session, user_id: int):
    return db.query(UserSetting).filter(
        UserSetting.user_id == user_id, UserSetting.key == SEEN_SETS_KEY
    ).first()


def _seen_set_ids(db: Session, user_id: int) -> set[str]:
    row = _setting_row(db, user_id)
    try:
        values = json.loads(row.value) if row else []
    except (TypeError, ValueError):
        return set()
    return {str(value) for value in values} if isinstance(values, list) else set()


def unseen_new_set_filter(db: Session, user: User):
    """Predicate for sets that are still new to this trainer."""
    clauses = [Set.is_new == True]
    joined_at = getattr(user, "created_at", None)
    if joined_at is not None:
        clauses.append(or_(Set.new_detected_at.is_(None), Set.new_detected_at >= joined_at))
    seen = _seen_set_ids(db, user.id)
    if seen:
        clauses.append(Set.id.notin_(seen))
    return and_(*clauses)


def unseen_new_set_ids(db: Session, user: User) -> set[str]:
    return {set_id for (set_id,) in db.query(Set.id).filter(unseen_new_set_filter(db, user)).all()}


def mark_new_sets_seen(db: Session, user: User, set_ids: list[str] | None = None) -> None:
    """Dismiss the given new sets, or all of them, for this trainer only. Does not commit."""
    flagged = {set_id for (set_id,) in db.query(Set.id).filter(Set.is_new == True).all()}
    added = flagged if set_ids is None else flagged.intersection(set_ids)
    if not added:
        return
    # Only ids that are still flagged are kept, so the stored list cannot grow without bound.
    value = json.dumps(sorted((_seen_set_ids(db, user.id) & flagged) | added))
    row = _setting_row(db, user.id)
    if row:
        row.value = value
    else:
        db.add(UserSetting(user_id=user.id, key=SEEN_SETS_KEY, value=value))


def expire_new_sets(db: Session, now: datetime.datetime | None = None) -> int:
    """Stop flagging sets detected more than NEW_SET_WINDOW_DAYS ago, and drop their ids from every
    trainer's seen list so neither grows without bound. Returns the number of sets expired. Does not commit."""
    cutoff = (now or datetime.datetime.utcnow()) - datetime.timedelta(days=NEW_SET_WINDOW_DAYS)
    expired = db.query(Set).filter(Set.is_new == True, Set.new_detected_at < cutoff).update(  # noqa: E712
        {Set.is_new: False}, synchronize_session=False
    )
    flagged = {set_id for (set_id,) in db.query(Set.id).filter(Set.is_new == True).all()}  # noqa: E712
    for row in db.query(UserSetting).filter(UserSetting.key == SEEN_SETS_KEY).all():
        try:
            values = json.loads(row.value)
        except (TypeError, ValueError):
            continue
        if not isinstance(values, list):
            continue
        kept = sorted({str(v) for v in values} & flagged)
        if kept != values:
            row.value = json.dumps(kept)
    return expired
