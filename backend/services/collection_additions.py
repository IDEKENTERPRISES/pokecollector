"""The dated record of every card addition (table ``collection_additions``).

A collection row only knows its current quantity. Copies merged into an existing row, or sold and
traded later, would vanish from the weekly recap, Wrapped, the add-a-card quest and big pulls. So
each addition is recorded here, in the same transaction as the quantity change, and those readers
use it instead of the row.

Rules (see docs/BACKEND.md):
- Selling, trading out or swapping away copies never touches the record.
- Correcting a mistake does: deleting a row or lowering its quantity by hand takes the removed
  copies off that row's additions, newest first, but only additions made in the last 7 days.
- A trade's incoming cards have their own additions, kept in step when the trade is edited.
- Callers hold ``lock_user_card_allocations`` first. Sessions do not autoflush, so every helper
  flushes what it needs and never relies on a pending query.
"""
from __future__ import annotations

import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Card, CollectionAddition, CollectionItem

SOURCES = ("add", "scan", "csv", "edit", "trade", "backfill")
CORRECTION_WINDOW = datetime.timedelta(days=7)


def _now() -> datetime.datetime:
    return datetime.datetime.utcnow()


def record_addition(
    db: Session,
    item: CollectionItem,
    quantity: int,
    source: str = "add",
    *,
    now: datetime.datetime | None = None,
    trade_id: int | None = None,
    trade_item_id: int | None = None,
) -> CollectionAddition | None:
    """Record ``quantity`` copies added to ``item`` now. A later merged add starts with no acquired date."""
    quantity = int(quantity or 0)
    if quantity < 1 or item.user_id is None or item.card_id is None:
        return None
    if item.id is None:
        db.flush()
    addition = CollectionAddition(
        user_id=item.user_id,
        collection_item_id=item.id,
        card_id=item.card_id,
        variant=item.variant or "Normal",
        lang=item.lang,
        quantity=quantity,
        added_at=now or _now(),
        acquired_at=None,
        source=source,
        trade_id=trade_id,
        trade_item_id=trade_item_id,
    )
    db.add(addition)
    return addition


def _take_off(rows: list[CollectionAddition], quantity: int, db: Session) -> int:
    """Remove up to ``quantity`` copies from ``rows`` (already in the order to consume); returns the amount removed."""
    remaining = quantity
    for row in rows:
        if remaining <= 0:
            break
        take = min(remaining, int(row.quantity or 0))
        if take <= 0:
            continue
        remaining -= take
        if take >= int(row.quantity or 0):
            db.delete(row)
        else:
            row.quantity = int(row.quantity) - take
    return quantity - remaining


def remove_recent_additions(
    db: Session,
    collection_item_id: int,
    quantity: int,
    *,
    now: datetime.datetime | None = None,
) -> int:
    """A mistake was corrected by hand: take ``quantity`` copies off the row's additions, newest first,
    only from additions made in the last 7 days. Returns the number of copies taken off."""
    if quantity < 1:
        return 0
    cutoff = (now or _now()) - CORRECTION_WINDOW
    db.flush()
    rows = db.query(CollectionAddition).filter(
        CollectionAddition.collection_item_id == collection_item_id,
        CollectionAddition.added_at >= cutoff,
    ).order_by(CollectionAddition.added_at.desc(), CollectionAddition.id.desc()).all()
    return _take_off(rows, int(quantity), db)


def set_acquired_at(db: Session, collection_item_id: int, acquired_at: datetime.datetime | None) -> None:
    """The owner's own date for a row applies to every addition it already has (cleared with None)."""
    db.flush()
    db.query(CollectionAddition).filter(
        CollectionAddition.collection_item_id == collection_item_id
    ).update({CollectionAddition.acquired_at: acquired_at}, synchronize_session=False)


def sync_identity(db: Session, item: CollectionItem) -> None:
    """The row's card, variant or language changed: its additions follow."""
    if item.id is None:
        return
    db.flush()
    db.query(CollectionAddition).filter(CollectionAddition.collection_item_id == item.id).update(
        {
            CollectionAddition.card_id: item.card_id,
            CollectionAddition.variant: item.variant or "Normal",
            CollectionAddition.lang: item.lang,
        },
        synchronize_session=False,
    )


def move_additions_to_card(db: Session, collection_item_ids: list[int], card_id: str) -> None:
    """A custom card moved to a catalogue card: re-point the additions of the moved rows."""
    if not collection_item_ids:
        return
    db.flush()
    db.query(CollectionAddition).filter(
        CollectionAddition.collection_item_id.in_(collection_item_ids)
    ).update({CollectionAddition.card_id: card_id}, synchronize_session=False)


def move_additions_between_rows(db: Session, from_item_id: int, to_item: CollectionItem) -> None:
    """Two rows merged into one (custom-card migration); no copy is added or removed."""
    db.flush()
    db.query(CollectionAddition).filter(CollectionAddition.collection_item_id == from_item_id).update(
        {
            CollectionAddition.collection_item_id: to_item.id,
            CollectionAddition.card_id: to_item.card_id,
            CollectionAddition.variant: to_item.variant or "Normal",
            CollectionAddition.lang: to_item.lang,
        },
        synchronize_session=False,
    )


def sync_trade_item_additions(
    db: Session,
    *,
    user_id: int,
    trade_id: int,
    trade_item_id: int,
    quantity: int,
    item: CollectionItem | None,
    card_id: str | None = None,
    variant: str | None = None,
    lang: str | None = None,
    now: datetime.datetime | None = None,
) -> None:
    """Make a trade's own additions for one incoming trade item total ``quantity`` copies.

    Used for the first write and for every edit, so a trade is never counted twice. Fewer copies
    take the newest additions of this trade item off (no 7-day limit: the trade itself changed);
    more copies add the difference now. Identity changes are applied to what stays. ``item`` is the
    collection row now holding the copies.
    """
    def load():
        db.flush()
        return db.query(CollectionAddition).filter(
            CollectionAddition.trade_item_id == trade_item_id,
            CollectionAddition.user_id == user_id,
        ).order_by(CollectionAddition.added_at.desc(), CollectionAddition.id.desc()).all()

    rows = load()
    current = sum(int(r.quantity or 0) for r in rows)
    quantity = max(int(quantity or 0), 0)
    if quantity < current:
        _take_off(rows, current - quantity, db)
        rows = load()
    for row in rows:
        if variant is not None:
            row.variant = variant or "Normal"
        if lang is not None:
            row.lang = lang
        if card_id is not None:
            row.card_id = card_id
        if item is not None and item.id is not None:
            row.collection_item_id = item.id
    if quantity > current and item is not None:
        record_addition(db, item, quantity - current, "trade", now=now, trade_id=trade_id, trade_item_id=trade_item_id)


# ---- reading ----

def acquired_expr():
    """The date a copy counts for: the owner's own date, else when it was added."""
    return func.coalesce(CollectionAddition.acquired_at, CollectionAddition.added_at)


def additions_in_period(
    db: Session,
    user_id: int,
    start: datetime.datetime,
    end: datetime.datetime,
    visibility_filter=None,
) -> list[tuple[CollectionAddition, Card]]:
    """Additions whose counted date falls in [start, end), with their card, oldest first."""
    query = db.query(CollectionAddition, Card).join(Card, Card.id == CollectionAddition.card_id).filter(
        CollectionAddition.user_id == user_id,
        acquired_expr() >= start,
        acquired_expr() < end,
    )
    if visibility_filter is not None:
        query = query.filter(visibility_filter)
    return query.order_by(acquired_expr().asc(), CollectionAddition.id.asc()).all()


def additions_added_between(
    db: Session, user_id: int, start: datetime.datetime, end: datetime.datetime
) -> list[CollectionAddition]:
    """Additions made (by ``added_at``, not the owner's date) in [start, end): what "today" means."""
    return db.query(CollectionAddition).filter(
        CollectionAddition.user_id == user_id,
        CollectionAddition.added_at >= start,
        CollectionAddition.added_at < end,
    ).all()
