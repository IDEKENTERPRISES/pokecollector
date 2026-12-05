"""The dump taken just before a restore, so the restore can be undone."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_KEEP = 5
_NAME = re.compile(r"^pre-restore-\d{8}T\d{6}Z(-\d+)?\.sql$")


class PreRestoreBackupFailed(RuntimeError):
    """No safety copy could be written, so nothing may be restored."""


def _keep() -> int:
    try:
        return max(1, int(os.getenv("PRE_RESTORE_BACKUP_KEEP", str(DEFAULT_KEEP))))
    except ValueError:
        return DEFAULT_KEEP


def _prune(folder: Path, keep: int, newest: Path) -> None:
    older = sorted(
        (path for path in folder.glob("pre-restore-*.sql") if _NAME.match(path.name) and path != newest),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    for path in older[max(keep - 1, 0):]:
        try:
            path.unlink()
            logger.info("Removed old pre-restore backup %s", path.name)
        except OSError:
            logger.warning("Could not remove old pre-restore backup %s", path, exc_info=True)


def create_pre_restore_backup(params: dict, directory: str | Path, timeout: int) -> Path:
    """pg_dump to ``pre-restore-<UTC>.sql`` and keep the newest few.

    Written to a temporary file and renamed, so a half-written file never looks like a
    backup. Image cache rows are left out, like the other safety dumps: they are fetched
    again on demand. Raises PreRestoreBackupFailed."""
    folder = Path(directory)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = folder / f"pre-restore-{stamp}.sql"
    suffix = 1
    while final.exists():
        suffix += 1
        final = folder / f"pre-restore-{stamp}-{suffix}.sql"
    temp = folder / f".{final.name}.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["PGPASSWORD"] = params["password"]
        command = [
            "pg_dump",
            "-h", params["host"], "-p", params["port"], "-U", params["user"], "-d", params["dbname"],
            "-f", str(temp),
            "--clean", "--if-exists", "--no-owner", "--no-privileges",
            "--exclude-table-data", "image_cache",
        ]
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0:
            logger.error("pre-restore pg_dump failed: %s", result.stderr)
            raise RuntimeError("pg_dump failed")
        if not temp.exists() or temp.stat().st_size == 0:
            raise RuntimeError("pg_dump wrote an empty file")
        os.replace(temp, final)
    except Exception as exc:
        logger.error("Pre-restore backup failed: %s", exc, exc_info=True)
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise PreRestoreBackupFailed(
            "The safety backup before the restore could not be made, so nothing was restored. "
            "See the server log."
        ) from None
    _prune(folder, _keep(), final)
    return final
