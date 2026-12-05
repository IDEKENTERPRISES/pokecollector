from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from api.auth import get_current_user
from sqlalchemy.orm import Session
from database import get_db
from models import Setting, SyncLog, User
from services.sync_service import perform_sync, perform_price_sync
import datetime
import json
import logging

from services import sync_progress
from services.sync_intervals import (
    FULL_SYNC_KEY,
    PRICE_SYNC_KEY,
    SYNC_INTERVAL_LIMITS,
    parse_sync_interval,
)

router = APIRouter()
logger = logging.getLogger(__name__)

_sync_running = False
_price_sync_running = False


def _ensure_utc_z(dt) -> str:
    """Convert a datetime to ISO string with Z suffix (UTC marker)."""
    if dt is None:
        return None
    # If naive (no tzinfo), treat as UTC
    if dt.tzinfo is None:
        return dt.strftime('%Y-%m-%dT%H:%M:%SZ')
    # If aware, convert to UTC
    utc_dt = dt.astimezone(datetime.timezone.utc)
    return utc_dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _retry_payload(sync_log: SyncLog):
    """{retried, recovered, still_failing, permanent} of the end-of-sync retries, or None."""
    try:
        data = json.loads(sync_log.retry_summary) if sync_log.retry_summary else None
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sync_log_payload(sync_log: SyncLog | None):
    if not sync_log:
        return None
    return {
        "status": sync_log.status,
        "started_at": _ensure_utc_z(sync_log.started_at),
        "finished_at": _ensure_utc_z(sync_log.finished_at),
        "cards_updated": sync_log.cards_updated,
        "sets_updated": sync_log.sets_updated,
        "sync_type": sync_log.sync_type,
        "error_message": sync_log.error_message,
        "retry": _retry_payload(sync_log),
    }


@router.post("/")
def trigger_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually trigger a full sync. Admin only."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    global _sync_running
    if _sync_running:
        return {"message": "Sync already running", "status": "running"}

    def run_sync():
        global _sync_running
        _sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_sync(sync_db)
        except Exception:
            logger.exception("Background full sync failed")
        finally:
            _sync_running = False
            sync_db.close()

    background_tasks.add_task(run_sync)
    return {"message": "Sync started", "status": "started"}


@router.post("/prices")
def trigger_price_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    """Trigger a price-only sync."""
    global _price_sync_running
    if _price_sync_running:
        return {"message": "Price sync already running", "status": "running"}

    def run_price_sync():
        global _price_sync_running
        _price_sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_price_sync(sync_db)
        except Exception:
            logger.exception("Background price sync failed")
        finally:
            _price_sync_running = False
            sync_db.close()

    background_tasks.add_task(run_price_sync)
    return {"message": "Price sync started", "status": "started"}


@router.post("/prices/all")
def trigger_all_price_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    """Trigger a forced price sync for all tracked cards."""
    global _price_sync_running
    if _price_sync_running:
        return {"message": "Price sync already running", "status": "running"}

    def run_all_price_sync():
        global _price_sync_running
        _price_sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_price_sync(sync_db, force=True)
        except Exception:
            logger.exception("Background forced price sync failed")
        finally:
            _price_sync_running = False
            sync_db.close()

    background_tasks.add_task(run_all_price_sync)
    return {"message": "Full price sync started", "status": "started"}


def _save_sync_interval(db: Session, current_user: User, key: str, body: dict, field: str) -> int:
    """Admin check, range check, then store the server-wide interval."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    try:
        interval = parse_sync_interval(key, body.get(field, SYNC_INTERVAL_LIMITS[key][2]))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    row = db.query(Setting).filter(Setting.key == key).first()
    if row:
        row.value = str(interval)
    else:
        db.add(Setting(key=key, value=str(interval)))
    db.commit()
    return interval


@router.post("/reschedule-full")
def reschedule_full_sync(
    body: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reschedule the full sync job. Admin only. Body: {"interval_days": 5}"""
    from services.scheduler import reschedule_full_sync as _reschedule_full

    interval_days = _save_sync_interval(db, current_user, FULL_SYNC_KEY, body, "interval_days")
    try:
        _reschedule_full(interval_days)
    except Exception:
        pass  # Scheduler may not be running in all contexts
    return {"message": f"Full sync rescheduled to every {interval_days} days"}


@router.post("/reschedule-prices")
def reschedule_price_sync(
    body: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reschedule the price sync job. Admin only. Body: {"interval_minutes": 30}"""
    from services.scheduler import reschedule_price_sync as _reschedule_price

    interval_minutes = _save_sync_interval(db, current_user, PRICE_SYNC_KEY, body, "interval_minutes")
    try:
        _reschedule_price(interval_minutes)
    except Exception:
        pass  # Scheduler may not be running in all contexts
    return {"message": f"Price sync rescheduled to every {interval_minutes} minutes"}


@router.get("/status")
def get_sync_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get sync status and history."""
    global _sync_running, _price_sync_running

    last_sync = db.query(SyncLog).order_by(SyncLog.started_at.desc()).first()
    last_full_sync = db.query(SyncLog).filter(SyncLog.sync_type == "full").order_by(SyncLog.started_at.desc()).first()
    last_price_sync = db.query(SyncLog).filter(SyncLog.sync_type == "price").order_by(SyncLog.started_at.desc()).first()
    recent_syncs = db.query(SyncLog).order_by(SyncLog.started_at.desc()).limit(10).all()

    history = [
        {
            "id": s.id,
            "started_at": _ensure_utc_z(s.started_at),
            "finished_at": _ensure_utc_z(s.finished_at),
            "cards_updated": s.cards_updated,
            "sets_updated": s.sets_updated,
            "status": s.status,
            "error_message": s.error_message,
            "sync_type": s.sync_type,
            "retry": _retry_payload(s),
        }
        for s in recent_syncs
    ]

    return {
        "is_running": _sync_running,
        "is_price_sync_running": _price_sync_running,
        # {kind, stage, done, total} while a sync runs (total 0 = size not known yet), else None
        "progress": sync_progress.snapshot(),
        "last_sync": _sync_log_payload(last_sync),
        "last_full_sync": _sync_log_payload(last_full_sync),
        "last_price_sync": _sync_log_payload(last_price_sync),
        "history": history,
    }
