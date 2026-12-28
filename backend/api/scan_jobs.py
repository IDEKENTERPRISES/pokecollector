"""Authenticated API for persistent background card-scan jobs."""

from __future__ import annotations

import datetime
import json
import logging
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from api.auth import get_current_user
from database import get_db
from models import ScanJob, ScanJobItem, User
from schemas import CollectionItemCreate, CollectionItemResponse
from services.idempotency import (
    SCOPE_SCAN_ENQUEUE,
    begin_idempotent,
    check_expected_user,
    digest_uploads,
    fingerprint_scan,
    has_idempotency_key,
    replay_response,
)
from services import matcher_only, picture_first
from services.scan_candidate_images import fetch_and_cache_candidate_image
from services.scanner_reachability import WAITING_REASON, endpoint_reachable
from services.scan_providers import OPENAI, openai_base_url, openai_is_self_hosted
from services.scan_queue import (
    drain_scan_queue,
    job_progress,
    release_waiting_scans,
    resolve_scan_item,
    retry_scan_item,
)
from services.scan_storage import (
    ScanUploadError,
    create_scan_job,
    delete_scan_image,
    delete_job_directory,
    resolve_scan_path,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _release_waiting_if_matcher_only(db: Session, background_tasks: BackgroundTasks) -> None:
    """Matcher only: a scan that was waiting for the scanner when the switch went on is finished by the matcher on
    the next poll (the once-a-minute sweep does the same when nobody polls)."""
    if not matcher_only.enabled(db):
        return
    try:
        if release_waiting_scans(db):
            background_tasks.add_task(drain_scan_queue, max_items=50)
    except Exception:
        db.rollback()


class ResolveScanItemRequest(BaseModel):
    card_id: str | None = None


class ResolveAndAddScanItemRequest(CollectionItemCreate):
    confirmed_card_id: str
    # True when the trainer found the card with the search box instead of picking one of the scan's candidates.
    manual_search: bool = False


class ResolveAndAddScanItemResponse(BaseModel):
    item: dict
    collection_item: CollectionItemResponse


def _get_own_job(db: Session, job_id: int, current_user: User) -> ScanJob:
    job = (
        db.query(ScanJob)
        .filter(ScanJob.id == job_id, ScanJob.user_id == current_user.id)
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Scan job not found.")
    return job


def _get_own_item(
    db: Session,
    job_id: int,
    item_id: int,
    current_user: User,
    *,
    for_update: bool = False,
) -> ScanJobItem:
    _get_own_job(db, job_id, current_user)
    query = (
        db.query(ScanJobItem)
        .filter(ScanJobItem.id == item_id, ScanJobItem.job_id == job_id)
    )
    if for_update:
        # A caller may have loaded this row for an authorization/integrity
        # precheck before waiting on the lock. Force the database's current
        # values back into SQLAlchemy's identity-map instance after the wait.
        query = query.with_for_update().populate_existing()
    item = query.first()
    if item is None:
        raise HTTPException(status_code=404, detail="Scan item not found.")
    return item


def _item_payload(item: ScanJobItem) -> dict:
    from sqlalchemy.orm import object_session
    from services.scan_providers import scanner_config_hidden, user_scan_error

    recognized = item.recognized
    error = item.error
    db = object_session(item)
    owner_id = item.job.user_id if item.job is not None else None
    if db is not None and scanner_config_hidden(db, owner_id):
        # In global mode only administrators learn how the scanner is set up: no provider
        # names in the review, and no setup details in an error.
        error = user_scan_error(db, owner_id, error)
        if isinstance(recognized, dict) and "_gemini_fallback_used" in recognized:
            recognized = {k: v for k, v in recognized.items() if k != "_gemini_fallback_used"}
    return {
        "id": item.id,
        "position": item.position,
        "batch_mode": item.batch_mode,
        "status": item.status,
        "resolved": item.resolved,
        "attempts": item.attempts,
        "transient_failures": item.transient_failures,
        "recognized": recognized,
        "matches": item.matches,
        "error": error,
        "has_image": bool(item.image_path),
        "next_attempt_at": (
            item.next_attempt_at.isoformat() if item.next_attempt_at else None
        ),
        "retry_reason": item.retry_reason,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def _requested_individual_positions(raw: str | None, file_count: int) -> list[int]:
    """Parse and validate the client's "scan this photo on its own" selection."""
    try:
        requested_individual = json.loads(raw or "[]")
        if (
            not isinstance(requested_individual, list)
            or any(type(position) is not int for position in requested_individual)
            or len(set(requested_individual)) != len(requested_individual)
            or any(position < 0 or position >= file_count for position in requested_individual)
        ):
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid individual scan selection.")
    return requested_individual


@router.post("/recognize/jobs")
async def enqueue_scan_job(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    individual_positions: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    request: Request = None,
):
    """Sanitize a batch, persist it, and return without waiting for its provider."""
    from services.scan_providers import (
        get_provider,
        require_scanner_capability_mode,
    )

    headers = request.headers if request is not None else None
    check_expected_user(current_user, headers)
    idem = None
    if has_idempotency_key(headers):
        # Keyed path: validate the selection, fingerprint the photos, and replay
        # before any provider/credential check so a retry after success never
        # fails because the user removed a key in the meantime.
        requested_individual = _requested_individual_positions(individual_positions, len(files))
        digests = await digest_uploads(files)
        idem = begin_idempotent(
            db, current_user, headers,
            scope=SCOPE_SCAN_ENQUEUE,
            fingerprint=fingerprint_scan(SCOPE_SCAN_ENQUEUE, requested_individual, digests),
        )
        if idem.replay is not None:
            return replay_response(idem.replay)

    from services.scan_providers import user_scan_error

    only_matcher = matcher_only.enabled(db)
    provider = None
    if not only_matcher:  # Matcher only needs no provider, credential or capability check
        provider = get_provider(db, current_user.id)
        require_scanner_capability_mode(
            db, current_user.id, provider.name, provider.model()
        )
        if provider.requires_credential() and not provider.credential(db, current_user.id):
            raise HTTPException(
                status_code=400,
                detail=user_scan_error(db, current_user.id, provider.missing_credential_message()),
            )
    if idem is None:
        requested_individual = _requested_individual_positions(individual_positions, len(files))

    # Every photo is recognised on its own, whatever the client asked for: a composite (several cards in
    # one model call) shrinks each card until its number is unreadable, and the picture matcher works per
    # photo anyway. The composite code in services/scan_queue.py is kept but no job is created for it.
    batch_modes = [False] * len(files)
    before_commit = None
    if idem is not None and idem.active:
        def before_commit(job):
            idem.record(db, 200, jsonable_encoder(job_progress(db, job)))

    try:
        job = await create_scan_job(
            db,
            current_user.id,
            files,
            batch_modes=batch_modes,
            before_commit=before_commit,
            # Only a self-hosted model is sent the guide-frame crop; Gemini and
            # OpenAI proper keep receiving the whole photo.
            crop_for_recognition=(provider is not None and provider.name == OPENAI and openai_is_self_hosted()),
        )
    except ScanUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Shadow mode (nonprod, diagnostics consent only): the picture matcher also looks at each stored photo,
    # in its own low-priority thread. It never waits for or changes the real recognition below.
    from services.card_match import shadow as matcher_shadow

    matcher_shadow.schedule_job(db, current_user.id, job)
    background_tasks.add_task(drain_scan_queue, max_items=len(files))
    return job_progress(db, job)


@router.get("/recognize/jobs")
def list_scan_jobs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return active or actionable jobs for the current user's scan inbox."""
    jobs = (
        db.query(ScanJob)
        .join(ScanJobItem, ScanJobItem.job_id == ScanJob.id)
        .filter(
            ScanJob.user_id == current_user.id,
            ScanJobItem.resolved.is_(False),
        )
        .distinct()
        .order_by(ScanJob.created_at.desc())
        .all()
    )
    return {"jobs": [job_progress(db, job) for job in jobs]}


QUEUE_STATUS_ORDER = {"done": 0, "failed": 0, "pending": 1, "processing": 1, "retrying": 1}


@router.get("/recognize/queue")
def list_scan_queue(
    background_tasks: BackgroundTasks,
    limit: int | None = Query(None, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every scan still waiting on the trainer as ONE list, oldest first, whichever upload it came from.

    Uploads are cut into several jobs (the phone sends a big batch in chunks), so the jobs are an
    implementation detail: the review flow and the inbox read this flat list instead. No fixed cap;
    ``limit``/``offset`` page it when a client wants to.
    """
    _release_waiting_if_matcher_only(db, background_tasks)
    query = (
        db.query(ScanJobItem)
        .join(ScanJob, ScanJob.id == ScanJobItem.job_id)
        .options(joinedload(ScanJobItem.job))
        .filter(ScanJob.user_id == current_user.id, ScanJobItem.resolved.is_(False))
        .order_by(ScanJob.created_at.asc(), ScanJob.id.asc(), ScanJobItem.position.asc(), ScanJobItem.id.asc())
    )
    rows = query.all()
    counts = {"ready": 0, "failed": 0, "processing": 0, "waiting": 0}
    for item in rows:
        if item.status == "done":
            counts["ready"] += 1
        elif item.status == "failed":
            counts["failed"] += 1
        elif item.status == "retrying" and item.retry_reason == WAITING_REASON:
            counts["waiting"] += 1
        else:
            counts["processing"] += 1
    page = rows[offset:] if limit is None else rows[offset:offset + limit]
    return {
        "total": len(rows),
        "offset": offset,
        "counts": counts,
        "items": [
            {**_item_payload(item), "job_id": item.job_id, "expires_at": item.job.expires_at.isoformat() if item.job and item.job.expires_at else None}
            for item in page
        ],
    }


@router.get("/recognize/jobs/{job_id}")
def get_scan_job(
    job_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Poll progress and read every item for review, resolved ones included.

    Resolved items are kept (not filtered out) so the review page can render
    them as a collapsed, already-handled row instead of them simply vanishing
    once the list refetches — the point of collapsing rather than removing is
    that a reviewer working through a long batch can still see what they just
    confirmed. `GET /recognize/jobs` is the separate "still needs attention"
    inbox listing and keeps filtering resolved items out of *that* count.
    """
    _release_waiting_if_matcher_only(db, background_tasks)
    job = _get_own_job(db, job_id, current_user)
    items = (
        db.query(ScanJobItem)
        .filter(ScanJobItem.job_id == job.id)
        .order_by(ScanJobItem.position.asc())
        .all()
    )
    return {**job_progress(db, job), "items": [_item_payload(item) for item in items]}


@router.get("/recognize/jobs/{job_id}/items/{item_id}/image")
def get_scan_job_item_image(
    job_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _get_own_item(db, job_id, item_id, current_user)
    if not item.image_path:
        raise HTTPException(status_code=404, detail="Scan photo not found.")
    try:
        path = resolve_scan_path(item.image_path)
    except ScanUploadError:
        raise HTTPException(status_code=404, detail="Scan photo not found.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Scan photo not found.")
    return FileResponse(path, media_type="image/jpeg", filename="scan.jpg")


@router.get("/recognize/jobs/{job_id}/items/{item_id}/candidates/{index}/image")
async def get_scan_candidate_image(
    job_id: int,
    item_id: int,
    index: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A candidate's full-resolution scan, served from our own cache.

    Reviewing means comparing the photo against a candidate at full size, and
    proxying straight to the TCGdex asset CDN on every expand is slow enough
    to read as broken. `services.scan_candidate_images` pre-warms the top
    candidates during recognition, so this is usually a local cache read; a
    miss falls back to fetching (and caching) here.

    The URL is looked up from the item's own stored `matches`, never accepted
    from the caller — taking a client-supplied URL here would make this an
    open image-fetch proxy.
    """
    item = _get_own_item(db, job_id, item_id, current_user)
    matches = item.matches or []
    if not 0 <= index < len(matches):
        raise HTTPException(status_code=404, detail="Candidate image not found.")

    match = matches[index] if isinstance(matches[index], dict) else {}
    url = match.get("image_hd") or match.get("image")
    if not url:
        raise HTTPException(status_code=404, detail="Candidate image not found.")

    result = await fetch_and_cache_candidate_image(db, url)
    if result is None:
        raise HTTPException(status_code=502, detail="Could not load the candidate image.")
    data, content_type = result
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.post("/recognize/jobs/{job_id}/items/{item_id}/resolve")
def resolve_scan_job_item(
    job_id: int,
    item_id: int,
    data: ResolveScanItemRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _get_own_item(db, job_id, item_id, current_user, for_update=True)
    if item.resolved:
        raise HTTPException(status_code=409, detail="This scan has already been handled.")
    if item.status not in {"done", "failed"}:
        raise HTTPException(status_code=409, detail="This scan is still being processed.")
    card_id = str((data.card_id if data else "") or "").strip() or None
    if card_id:
        allowed_ids = {
            str(match.get("tcg_card_id") or "")
            for match in (item.matches or [])
            if isinstance(match, dict)
        }
        if card_id not in allowed_ids:
            raise HTTPException(status_code=422, detail="Confirmed card is not a scan candidate.")
        from services.scan_trace import record_ground_truth

        record_ground_truth(current_user.id, job_id, item_id, card_id)
    return _item_payload(resolve_scan_item(db, item))


@router.post(
    "/recognize/jobs/{job_id}/items/{item_id}/resolve-and-add",
    response_model=ResolveAndAddScanItemResponse,
)
def resolve_and_add_scan_job_item(
    job_id: int,
    item_id: int,
    data: ResolveAndAddScanItemRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atomically add a reviewed card and mark its scan handled.

    Locking the scan row makes retries and concurrent tabs idempotent: only
    the first request can increment the collection quantity.
    """
    from api.collection import (
        _annotate_collection_item,
        _collection_item_language,
        _upsert_collection_item,
        ensure_card_exists,
    )
    from services import pokemon_api
    from services.scan_trace import record_ground_truth, record_manual_trace

    collection_data = CollectionItemCreate(**data.model_dump(exclude={"confirmed_card_id", "manual_search"}))
    manual_search = bool(data.manual_search)
    confirmed_card_id = str(data.confirmed_card_id or "").strip()
    submitted_tcg_card_id, _ = pokemon_api.strip_lang_suffix(collection_data.card_id)

    def validate_review(row: ScanJobItem) -> None:
        if row.resolved:
            raise HTTPException(status_code=409, detail="This scan has already been handled.")
        waiting = row.status == "retrying" and row.retry_reason == WAITING_REASON
        if row.status != "done" and not (manual_search and (row.status == "failed" or waiting)):
            raise HTTPException(status_code=409, detail="This scan is not ready to add.")
        if manual_search:
            # A card found by search can be any catalogue card; the submitted card still has to be the confirmed one.
            if not confirmed_card_id or submitted_tcg_card_id != confirmed_card_id:
                raise HTTPException(status_code=422, detail="Collection card does not match the confirmed card.")
            return
        allowed_ids = {
            str(match.get("tcg_card_id") or "")
            for match in (row.matches or [])
            if isinstance(match, dict)
        }
        if not confirmed_card_id or confirmed_card_id not in allowed_ids:
            raise HTTPException(status_code=422, detail="Confirmed card is not a scan candidate.")
        if submitted_tcg_card_id != confirmed_card_id:
            raise HTTPException(status_code=422, detail="Collection card does not match the confirmed candidate.")

    # Check authorization and request integrity before a missing catalogue
    # card is fetched or written.
    validate_review(_get_own_item(db, job_id, item_id, current_user))
    # A candidate normally already exists locally. If it does not, perform
    # the potentially committing catalogue import before taking the scan-row
    # lock; no commit may occur between that lock and the atomic final commit.
    if not collection_data.card_id.startswith("custom-"):
        item_lang = _collection_item_language(collection_data.card_id, collection_data.lang)
        tcg_card_id, _ = pokemon_api.strip_lang_suffix(collection_data.card_id)
        ensure_card_exists(db, f"{tcg_card_id}_{item_lang}", lang=item_lang)

    item = _get_own_item(db, job_id, item_id, current_user, for_update=True)
    # Revalidate under the row lock: another tab may have resolved it between
    # the harmless precheck and this transaction.
    validate_review(item)

    _status, collection_item = _upsert_collection_item(
        db,
        current_user,
        collection_data,
        ensure_catalogue_card=False,
        source="scan",
    )
    relative_path = item.image_path
    had_matches = bool(item.matches)
    photo_bytes = None
    if manual_search and relative_path:
        try:
            photo_bytes = resolve_scan_path(relative_path).read_bytes()
        except (OSError, ScanUploadError):
            photo_bytes = None
    item.resolved = True
    item.image_path = None
    item.updated_at = datetime.datetime.utcnow()
    picture_first.record_confirmation(item, confirmed_card_id)
    db.commit()
    # The card is added and the scan resolved: from here a failing side effect
    # is logged, never raised, so the caller still gets the committed result
    # (a retry would only meet a 409).
    labelled = False
    try:
        labelled = record_ground_truth(
            current_user.id, job_id, item_id, confirmed_card_id,
            manual=manual_search, had_matches=had_matches, lang=collection_data.lang,
        )
    except Exception:
        logger.exception("Recording the scan confirmation failed for item %s", item_id)
    if manual_search and not labelled and not had_matches:
        try:
            record_manual_trace(
                db, current_user.id, job_id, item_id, confirmed_card_id,
                image_bytes=photo_bytes, lang=collection_data.lang,
            )
        except Exception:
            logger.exception("Recording the manual scan trace failed for item %s", item_id)
    for row in (item, collection_item):
        try:
            db.refresh(row)
        except Exception:
            logger.exception("Refreshing after resolving scan item %s failed", item_id)
    try:
        delete_scan_image(relative_path)
    except Exception:
        logger.exception("Deleting the review photo failed for item %s", item_id)
    return {
        "item": _item_payload(item),
        "collection_item": _annotate_collection_item(db, current_user, collection_item),
    }


@router.post("/recognize/jobs/{job_id}/items/{item_id}/retry")
async def retry_scan_job_item(
    job_id: int,
    item_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _get_own_item(db, job_id, item_id, current_user)
    if item.status == "retrying" and item.retry_reason == WAITING_REASON and not matcher_only.enabled(db):
        # "Try now": look again right away rather than waiting for the minute tick.
        if not await endpoint_reachable(openai_base_url(), force=True):
            return _item_payload(item)
    try:
        retry_scan_item(db, item)
    except (ValueError, ScanUploadError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    background_tasks.add_task(drain_scan_queue, max_items=1)
    return _item_payload(item)


@router.post("/recognize/jobs/{job_id}/items/{item_id}/wait")
def wait_for_scanner(
    job_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """"Wait for the scanner": a scan the picture sent to the inbox unsure goes back to the waiting state."""
    if matcher_only.enabled(db):
        raise HTTPException(status_code=409, detail=matcher_only.MESSAGE)
    item = _get_own_item(db, job_id, item_id, current_user, for_update=True)
    if not picture_first.can_wait(item):
        raise HTTPException(status_code=409, detail="This scan cannot wait for the scanner.")
    picture_first.put_back_to_wait(db, item)
    db.refresh(item)
    return _item_payload(item)


@router.delete("/recognize/jobs/{job_id}")
def delete_scan_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = _get_own_job(db, job_id, current_user)
    db.delete(job)
    db.commit()
    delete_job_directory(job_id)
    return {"deleted": job_id}
