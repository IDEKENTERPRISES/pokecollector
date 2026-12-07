"""Bounds for user-entered money amounts (prices, sales, cash, alert levels).

An amount must be finite, zero or more, and at most ``MAX_MONEY``. A NaN or
Infinity cannot be sent back as JSON, so one stored value would break every
response that includes it or a total built from it.
"""
import logging
import math

# Far above any real card or sealed product, far below where totals overflow.
MAX_MONEY = 100_000_000.0


def is_valid_money(value) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number) and 0 <= number <= MAX_MONEY


def stored_money(value) -> float:
    """A stored amount as used in totals: anything invalid counts as 0."""
    return float(value) if is_valid_money(value) else 0.0


def finite_or_zero(value) -> float:
    """For stored totals and profit/loss, which may be large or negative."""
    number = float(value or 0)
    return number if math.isfinite(number) else 0.0


def log_money_cleanup(statement: str, rowcount) -> None:
    """Say how many stored amounts a clean-up statement changed (nothing is logged for 0 rows)."""
    if rowcount and rowcount > 0:
        logging.getLogger(__name__).warning(
            "Stored amount clean-up changed %s row(s): %s", rowcount, " ".join(statement.split())
        )


def money_cleanup_statements() -> list[str]:
    """PostgreSQL fix-ups for amounts stored before they were validated.

    Idempotent. PostgreSQL sorts NaN above every number, so ``> max`` also
    catches it. Optional amounts become NULL (unknown); required ones, and a
    sale amount (NULL would mean "not sold"), become 0.
    """
    limit = int(MAX_MONEY)
    columns = (
        ("collection", "purchase_price", "NULL"),
        ("product_cards", "purchase_price", "NULL"),
        ("trade_items", "purchase_price", "NULL"),
        ("trade_items", "value_per_card", "0"),
        ("trade_items", "value_total", "0"),
        ("product_purchases", "purchase_price", "0"),
        ("product_purchases", "current_value", "NULL"),
        ("product_purchases", "sold_price", "0"),
        ("product_ledger_entries", "amount", "0"),
        ("wishlist", "price_alert_above", "NULL"),
        ("wishlist", "price_alert_below", "NULL"),
    )
    statements = []
    for table, column, replacement in columns:
        # A line total may legitimately be quantity (up to 999) times the maximum.
        upper = limit * 999 if column == "value_total" else limit
        statements.append(
            f"UPDATE {table} SET {column} = {replacement} WHERE {column} < 0 OR {column} > {upper}"
        )
    # Daily portfolio history is derived from the amounts above. Totals may be
    # negative, so only non-finite values are reset.
    for column in (
        "total_value", "total_cost", "cards_value", "products_value", "cards_cost",
        "products_cost", "performance_cost_basis", "realized_value", "unrealized_pnl",
        "realized_pnl", "total_pnl",
    ):
        statements.append(
            f"UPDATE portfolio_snapshots SET {column} = 0 "
            f"WHERE {column} >= 'Infinity'::float8 OR {column} <= '-Infinity'::float8"
        )
    return statements
