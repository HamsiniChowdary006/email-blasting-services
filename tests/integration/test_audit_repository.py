from datetime import UTC, datetime, timedelta
from pathlib import Path

from mailer.domain.ports import AuditRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations


def test_audit_repository_returns_empty_recent_list(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        entries = repository.recent(10)
    finally:
        database.close()

    assert entries == ()


def test_audit_repository_appends_and_reads_entry_detail(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    at = datetime(2026, 12, 8, 12, 34, 56, 789, tzinfo=UTC)
    try:
        repository.append(at, "client", "campaign_scheduled", {"campaign": "7"})
        entries = repository.recent(10)
    finally:
        database.close()

    assert len(entries) == 1
    assert entries[0].id >= 1
    assert entries[0].at == at.replace(microsecond=0)
    assert entries[0].actor == "client"
    assert entries[0].action == "campaign_scheduled"
    assert dict(entries[0].detail) == {"campaign": "7"}


def test_audit_repository_returns_most_recent_entries_first(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    start = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        repository.append(start, "client", "first", {})
        repository.append(start + timedelta(minutes=1), "client", "second", {})
        repository.append(start + timedelta(minutes=2), "developer", "third", {})
        entries = repository.recent(2)
        all_entries = repository.recent(10)
    finally:
        database.close()

    assert tuple(entry.action for entry in entries) == ("third", "second")
    assert tuple(entry.action for entry in all_entries) == (
        "third",
        "second",
        "first",
    )
    assert entries[0].id > entries[1].id


def test_audit_repository_orders_same_timestamp_by_insertion(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        repository.append(at, "client", "first", {})
        repository.append(at, "client", "second", {})
        entries = repository.recent(10)
    finally:
        database.close()

    assert tuple(entry.action for entry in entries) == ("second", "first")


def test_audit_repository_recent_with_zero_limit_returns_nothing(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        repository.append(at, "client", "first", {})
        entries = repository.recent(0)
    finally:
        database.close()

    assert entries == ()


def test_audit_repository_preserves_detail_values(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    detail = {"reason": "paused by guard", "note": "café", "empty": ""}
    try:
        repository.append(at, "system", "guard_tripped", detail)
        entries = repository.recent(1)
    finally:
        database.close()

    assert len(entries) == 1
    assert dict(entries[0].detail) == detail


def repository_for(tmp_path: Path) -> tuple[Database, AuditRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, SqliteAuditRepository(database)


def test_audit_repository_prunes_entries_older_than_24_months_on_append(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    old = datetime(2024, 12, 29, 12, tzinfo=UTC)
    boundary = datetime(2024, 12, 30, 12, tzinfo=UTC)
    now = datetime(2026, 12, 30, 12, tzinfo=UTC)
    try:
        repository.append(old, "client", "too_old", {})
        repository.append(boundary, "client", "exactly_24_months", {})
        repository.append(now, "client", "current", {})
        actions = tuple(entry.action for entry in repository.recent(10))
    finally:
        database.close()

    assert actions == ("current", "exactly_24_months")
