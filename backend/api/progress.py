import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.auth import get_current_user
from database import get_db
from models import User, UserAchievement, UserEvent
from services import delights, notifications, recap
from services.progress import daily
from services.progress.checkin import CheckinError, record_checkin
from services.progress.state import mark_users_dirty

router = APIRouter()


class CheckinRequest(BaseModel):
    # Old app versions still send `dates`; they are ignored. `time_zone` only seeds a first-time zone.
    time_zone: Optional[str] = None


@router.post("/checkin")
def checkin(
    body: CheckinRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Count today (server clock, the trainer's stored time zone) as a day the app was opened."""
    try:
        return record_checkin(db, current_user.id, body.time_zone)
    except CheckinError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/events")
def list_events(
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The current user's own progress events, newest first."""
    rows = db.query(UserEvent).filter(UserEvent.user_id == current_user.id).order_by(
        UserEvent.occurred_at.desc(), UserEvent.id.desc()
    ).limit(limit).all()
    return [
        {
            "id": row.id,
            "kind": row.kind,
            "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
            "subject_key": row.subject_key,
            "payload": row.payload or {},
        }
        for row in rows
    ]


class SeenRequest(BaseModel):
    ids: Optional[List[str]] = None
    quest_keys: Optional[List[str]] = None


def _unseen_query(db: Session, user_id: int):
    return db.query(UserAchievement).filter(
        UserAchievement.user_id == user_id, UserAchievement.seen_at.is_(None)
    ).order_by(UserAchievement.unlocked_at.asc(), UserAchievement.id.asc())


@router.get("/unlocks/unseen")
def unseen_unlocks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Badges earned and daily quests completed but not yet celebrated, oldest first. Works in
    single-user mode."""
    from services.achievements import registry_by_id

    known = registry_by_id()
    items = []
    for row in _unseen_query(db, current_user.id).all():
        config = known.get(row.achievement_id)
        if config is None:
            continue
        items.append({
            "id": config["id"],
            "name_key": config["name_key"],
            "description_key": config["description_key"],
            "tier": config["tier"],
            "track": config["track"],
            "art": config.get("art"),
            "badge_id": config.get("badge_id"),
            "unlocked_at": row.unlocked_at.isoformat() if row.unlocked_at else None,
        })
    today = daily.local_today(daily.user_zone(db, current_user.id))
    return {"unlocks": items, "quests": daily.unseen_quest_completions(db, current_user.id, today)}


@router.post("/unlocks/seen")
def mark_unlocks_seen(
    body: SeenRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark celebrations as seen. `ids` are badges and `quest_keys` are quest completions; with
    neither given, every unseen badge and quest is marked. Naming only one kind leaves the other."""
    everything = body.ids is None and body.quest_keys is None
    now = datetime.datetime.utcnow()
    count = 0
    if everything or body.ids is not None:
        query = _unseen_query(db, current_user.id)
        if body.ids is not None:
            query = query.filter(UserAchievement.achievement_id.in_(body.ids))
        for row in query.all():
            row.seen_at = now
            count += 1
    quests_marked = 0
    if everything or body.quest_keys is not None:
        quests_marked = daily.mark_quests_seen(db, current_user.id, None if everything else body.quest_keys)
    db.commit()
    return {"marked": count, "quests_marked": quests_marked}


def _today(db: Session, user_id: int) -> datetime.date:
    """The only day the server ever records: its own clock in the trainer's stored time zone."""
    return daily.local_today(daily.user_zone(db, user_id))


@router.get("/today")
def today_card(
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The Today card: streak, three quests, XP and level, the Pokémon of the day's ownership.
    Always today by the server's clock; a `date` from the client is accepted but ignored."""
    day = _today(db, current_user.id)
    return daily.today_summary(db, current_user.id, day)


class DayRequest(BaseModel):
    date: Optional[str] = None


@router.post("/daily/view")
def view_pokemon_of_day(
    body: DayRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The trainer looked at today's Pokémon: the "look at today's Pokémon" quest."""
    day = _today(db, current_user.id)
    daily.set_activity_flag(db, current_user.id, day, "viewed", True)
    db.commit()
    return daily.today_summary(db, current_user.id, day)


class WtpAnswer(BaseModel):
    date: str
    dex_id: int


@router.post("/wtp/answer")
def answer_wtp(
    body: WtpAnswer,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Record the trainer's one try at Who's That Pokémon. The first answer for a date wins, so
    replaying a result is harmless. Only today's puzzle can be answered; any other date is refused."""
    from services.progress.wtp import wtp_species

    day = _today(db, current_user.id)
    if body.date != day.isoformat():
        raise HTTPException(status_code=400, detail="only today's puzzle can be answered")
    answer = wtp_species(day)
    correct = body.dex_id == answer
    daily.set_activity_flag(db, current_user.id, day, "wtp", {"dex_id": body.dex_id, "correct": correct})
    row = daily.activity_row(db, current_user.id, day)
    stored = (row.data or {}).get("wtp") or {}
    db.commit()
    mark_users_dirty(db, [current_user.id])
    summary = daily.today_summary(db, current_user.id, day)
    return {"correct": bool(stored.get("correct")), "answer": answer, "chosen": stored.get("dex_id"), "today": summary}


@router.get("/recap/weekly")
def weekly_recap(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The last complete Monday–Sunday week (the ending week from Sunday 18:00 local time)."""
    data = recap.weekly_recap(db, current_user.id)
    if data.get("show") and data.get("has_activity"):
        # The Home card is showing this week, so its held push is not needed any more.
        if notifications.mark_seen_in_app(db, current_user.id, "weekly_recap", f"week:{data['week_key']}"):
            db.commit()
    return data


@router.get("/wrapped")
def wrapped(
    year: int = Query(..., ge=2000, le=2100),
    preview_date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A year in review, available 1 December to 15 January. `preview_date` pretends it is that day
    and works only when the WRAPPED_PREVIEW environment variable is set."""
    today = None
    if preview_date and recap.preview_enabled():
        today = datetime.date.fromisoformat(preview_date)
    try:
        data = recap.wrapped(db, current_user.id, year, today)
    except recap.WrappedUnavailable:
        raise HTTPException(status_code=404, detail="Wrapped is not available yet")
    if notifications.mark_seen_in_app(db, current_user.id, "wrapped", f"wrapped:{year}"):
        db.commit()
    return data


@router.get("/on-this-day")
def on_this_day(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Cards acquired on today's month and day in earlier years (the user's local time)."""
    return delights.on_this_day(db, current_user.id)
