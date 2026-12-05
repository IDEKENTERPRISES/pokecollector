"""Rules for a trainer name: printable characters only, unique ignoring case."""

from __future__ import annotations

import unicodedata

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import User

MIN_LENGTH = 2
MAX_LENGTH = 32

_EMOJI_PRESENTATION = "\ufe0f"
# Characters that draw nothing but are not in Unicode's control, format or space categories.
_BLANK_CHARACTERS = frozenset(
    "\u034f\u115f\u1160\u17b4\u17b5\u180b\u180c\u180d\u180f\u2800\u3164\uffa0"
    + "".join(map(chr, range(0xFE00, 0xFE10)))
    + "".join(map(chr, range(0xE0100, 0xE01F0)))
)


class TrainerNameError(ValueError):
    pass


def _is_unprintable(name: str, index: int) -> bool:
    char = name[index]
    category = unicodedata.category(char)
    if category.startswith("C") or category in ("Zl", "Zp"):
        return True
    if category == "Zs":
        return char != " "
    # An emoji written as symbol + presentation selector (a red heart, say) is visible.
    if char == _EMOJI_PRESENTATION and index and unicodedata.category(name[index - 1]) == "So":
        return False
    return char in _BLANK_CHARACTERS


def clean_trainer_name(raw: str | None, min_length: int = MIN_LENGTH) -> str:
    """The name to store, or TrainerNameError saying why it cannot be used."""
    name = unicodedata.normalize("NFC", raw if isinstance(raw, str) else "").strip()
    if len(name) < min_length:
        raise TrainerNameError(f"Username must be at least {min_length} characters")
    if len(name) > MAX_LENGTH:
        raise TrainerNameError(f"Username must be at most {MAX_LENGTH} characters")
    if any(_is_unprintable(name, index) for index in range(len(name))) or "  " in name:
        raise TrainerNameError("Username cannot contain invisible characters or repeated spaces")
    # Full-width letters, ligatures and the like pass for ordinary letters.
    if unicodedata.normalize("NFKC", name) != name:
        raise TrainerNameError("Username cannot contain look-alike forms of ordinary characters")
    return name


def trainer_name_taken(db: Session, name: str, exclude_user_id: int | None = None) -> bool:
    """Ignoring case; the database enforces the same with a unique index on lower(username)."""
    query = db.query(User.id).filter(func.lower(User.username) == func.lower(name))
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return query.first() is not None
