from datetime import UTC, date, datetime
from pathlib import Path

from mailer.domain.ports import AppStateRepository, LicenseStatus
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations


def test_app_state_repository_gets_migrated_defaults(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        state = repository.get()
    finally:
        database.close()

    assert state.paused is False
    assert state.paused_by_guard is False
    assert state.license_status is LicenseStatus.ACTIVE
    assert state.license_changed_at is None
    assert state.license_reason is None
    assert state.first_send_day is None


def test_app_state_repository_sets_paused_without_touching_guard(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    try:
        repository.set_paused(True)
        paused = repository.get()
        repository.set_paused(False)
        resumed = repository.get()
    finally:
        database.close()

    assert paused.paused is True
    assert paused.paused_by_guard is False
    assert resumed.paused is False


def test_app_state_repository_sets_paused_by_guard_without_touching_pause(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    try:
        repository.set_paused_by_guard(True)
        guarded = repository.get()
        repository.set_paused_by_guard(False)
        cleared = repository.get()
    finally:
        database.close()

    assert guarded.paused_by_guard is True
    assert guarded.paused is False
    assert cleared.paused_by_guard is False


def test_app_state_repository_sets_license_status_reason_and_time(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    changed_at = datetime(2026, 12, 8, 12, 34, 56, 789, tzinfo=UTC)
    try:
        repository.set_license(LicenseStatus.SUSPENDED, "payment overdue", changed_at)
        suspended = repository.get()
        repository.set_license(LicenseStatus.ACTIVE, None, changed_at)
        active = repository.get()
    finally:
        database.close()

    assert suspended.license_status is LicenseStatus.SUSPENDED
    assert suspended.license_reason == "payment overdue"
    assert suspended.license_changed_at == changed_at.replace(microsecond=0)
    assert active.license_status is LicenseStatus.ACTIVE
    assert active.license_reason is None
    assert active.license_changed_at == changed_at.replace(microsecond=0)


def test_app_state_repository_sets_first_send_day_only_once(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        first = repository.set_first_send_day(date(2026, 12, 8))
        second = repository.set_first_send_day(date(2026, 12, 9))
        same = repository.set_first_send_day(date(2026, 12, 8))
        state = repository.get()
    finally:
        database.close()

    assert first is True
    assert second is False
    assert same is False
    assert state.first_send_day == date(2026, 12, 8)


def repository_for(tmp_path: Path) -> tuple[Database, AppStateRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, SqliteAppStateRepository(database)
