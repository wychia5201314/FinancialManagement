"""System status: version, database size and the last backup (for Settings and the data check)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, Txn

STALE_HOURS = 36  # a daily backup more than a day and a half old has been missed


def backup_status(now: datetime | None = None) -> dict[str, Any] | None:
    """What the backup container last wrote, or None where there is no backup container
    (e.g. a development machine)."""
    path = Path(get_settings().backup_status_file)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    now = now or datetime.now(UTC)
    try:
        when = datetime.fromisoformat(data["time"])
    except (KeyError, ValueError):
        return {"ok": False, "problem": "The backup status file can't be read."}
    hours = (now - when).total_seconds() / 3600
    problem = None
    if data.get("result") != "ok":
        problem = "The last backup failed."
    elif hours > STALE_HOURS:
        problem = f"No backup for {int(hours)} hours: is the backup container running?"
    elif data.get("offsite") == "failed":
        problem = "The off-site copy failed; the local backup is fine."
    elif data.get("offsite") == "off":
        problem = "Backups are only on the server: set up the encrypted off-site copy."
    return {
        "ok": problem is None,
        "problem": problem,
        "time": when.isoformat(),
        "hours_ago": round(hours, 1),
        "file": data.get("file"),
        "size": data.get("size"),
        "offsite": data.get("offsite"),
        "message": data.get("message") or None,
    }


def system_status(db: Session) -> dict[str, Any]:
    size = db.scalar(text("SELECT pg_database_size(current_database())")) or 0
    return {
        "version": get_settings().app_version,
        "server_time": datetime.now(UTC).isoformat(),
        "database_bytes": int(size),
        "transactions": db.scalar(select(func.count()).select_from(Txn)) or 0,
        "accounts": db.scalar(select(func.count()).select_from(Account)) or 0,
        "backup": backup_status(),
    }
