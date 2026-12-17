from datetime import UTC, datetime
from pathlib import Path

from mailer.domain.errors import ProgrammerError
from mailer.infra.db.database import Database


def backup_database(
    source: Database, directory: Path, now: datetime, label: str
) -> Path:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ProgrammerError("Backup timestamps must be aware.")
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = now.astimezone(UTC).replace(microsecond=0).strftime("%Y%m%dT%H%M%SZ")
    destination = directory / f"mailer-{timestamp}-{label}.db"
    target = Database(destination)
    try:
        with source.lock, target.lock:
            source.connection.backup(target.connection)
        result = target.connection.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise ProgrammerError("Database backup integrity check failed.")
    finally:
        target.close()
    return destination


def last_backup_at(directory: Path) -> datetime | None:
    if not directory.is_dir():
        return None
    stamps = [entry.stat().st_mtime for entry in directory.iterdir() if entry.is_file()]
    if not stamps:
        return None
    return datetime.fromtimestamp(max(stamps), tz=UTC)
