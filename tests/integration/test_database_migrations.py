import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mailer.domain.errors import ProgrammerError
from mailer.infra.db.backup import backup_database
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.process_lock import ProcessLock


def migration_directory() -> Path:
    return Path("src/mailer/infra/db/migrations")


def migration_time() -> datetime:
    return datetime(2026, 12, 8, 12, tzinfo=UTC)


def test_migrator_applies_initial_schema_to_empty_database(tmp_path: Path) -> None:
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(
            database, migration_directory(), tmp_path / "backups", migration_time()
        )

        tables = database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        versions = database.connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchall()
    finally:
        database.close()

    assert {str(row["name"]) for row in tables} >= {
        "app_state",
        "campaigns",
        "recipients",
        "schema_migrations",
        "suppressions",
        "users",
    }
    assert [str(row["version"]) for row in versions] == [
        "0001",
        "0002",
        "0003",
        "0004",
        "0005",
    ]


def test_auth_migration_adds_lockout_columns_and_indexes(tmp_path: Path) -> None:
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(
            database, migration_directory(), tmp_path / "backups", migration_time()
        )
        user_columns = database.connection.execute(
            "SELECT name FROM pragma_table_info('users')"
        ).fetchall()
        otp_columns = database.connection.execute(
            "SELECT name FROM pragma_table_info('otp_challenges')"
        ).fetchall()
        indexes = database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    finally:
        database.close()

    assert "locked_until" in {str(row["name"]) for row in user_columns}
    assert "last_attempt_at" in {str(row["name"]) for row in otp_columns}
    assert {"sessions_user_id", "otp_challenges_user_created"} <= {
        str(row["name"]) for row in indexes
    }


def test_import_skip_migration_adds_table_and_index(tmp_path: Path) -> None:
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(
            database, migration_directory(), tmp_path / "backups", migration_time()
        )
        columns = database.connection.execute(
            "SELECT name FROM pragma_table_info('import_skips')"
        ).fetchall()
        indexes = database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    finally:
        database.close()

    assert {str(row["name"]) for row in columns} == {
        "id",
        "campaign_id",
        "row_number",
        "email_text",
        "reason",
        "detail",
    }
    assert "import_skips_campaign_row" in {str(row["name"]) for row in indexes}


def test_auth_migration_preserves_existing_users(tmp_path: Path) -> None:
    first_directory = tmp_path / "first"
    first_directory.mkdir()
    (first_directory / "0001_initial.sql").write_text(
        (migration_directory() / "0001_initial.sql").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(
            database, first_directory, tmp_path / "backups", migration_time()
        )
        database.connection.execute(
            "INSERT INTO users(email, role, created_at) VALUES (?, ?, ?)",
            ("client@example.com", "client", "2026-12-08T12:00:00Z"),
        )
        apply_migrations(
            database, migration_directory(), tmp_path / "backups", migration_time()
        )
        rows = database.connection.execute(
            "SELECT email, locked_until FROM users"
        ).fetchall()
    finally:
        database.close()

    assert [(str(row["email"]), row["locked_until"]) for row in rows] == [
        ("client@example.com", None)
    ]


def test_migrator_rerun_is_a_no_op(tmp_path: Path) -> None:
    database = Database(tmp_path / "mailer.db")
    backups = tmp_path / "backups"
    try:
        apply_migrations(database, migration_directory(), backups, migration_time())
        first = database.connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migrations"
        ).fetchall()
        apply_migrations(database, migration_directory(), backups, migration_time())
        second = database.connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migrations"
        ).fetchall()
    finally:
        database.close()

    assert second == first
    assert not backups.exists()


def test_migrator_aborts_when_applied_checksum_changes(tmp_path: Path) -> None:
    directory = tmp_path / "migrations"
    directory.mkdir()
    path = directory / "0001_initial.sql"
    path.write_text(
        "CREATE TABLE first_table (id INTEGER PRIMARY KEY) STRICT;\n", encoding="utf-8"
    )
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(database, directory, tmp_path / "backups", migration_time())
        path.write_text(
            "CREATE TABLE changed_table (id INTEGER PRIMARY KEY) STRICT;\n",
            encoding="utf-8",
        )

        with pytest.raises(ProgrammerError, match="checksum"):
            apply_migrations(
                database, directory, tmp_path / "backups", migration_time()
            )
    finally:
        database.close()


def test_migrator_aborts_when_database_has_newer_version(tmp_path: Path) -> None:
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(
            database, migration_directory(), tmp_path / "backups", migration_time()
        )
        database.connection.execute(
            "INSERT INTO schema_migrations(version, name, checksum, applied_at) "
            "VALUES (?, ?, ?, ?)",
            ("0006", "future", "checksum", "2026-12-08T12:00:00Z"),
        )

        with pytest.raises(ProgrammerError, match="newer"):
            apply_migrations(
                database, migration_directory(), tmp_path / "backups", migration_time()
            )
    finally:
        database.close()


def test_failed_migration_rolls_back_its_schema_and_history(tmp_path: Path) -> None:
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "0001_initial.sql").write_text(
        "CREATE TABLE retained_table (id INTEGER PRIMARY KEY) STRICT;\n"
        "CREATE TABLE retained_table (id INTEGER PRIMARY KEY) STRICT;\n",
        encoding="utf-8",
    )
    database = Database(tmp_path / "mailer.db")
    try:
        with pytest.raises(sqlite3.OperationalError):
            apply_migrations(
                database, directory, tmp_path / "backups", migration_time()
            )

        tables = database.connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'retained_table'"
        ).fetchall()
        migrations = database.connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchall()
    finally:
        database.close()

    assert tables == []
    assert migrations == []


def test_failed_backup_aborts_before_pending_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "0001_initial.sql").write_text(
        "CREATE TABLE existing_table (id INTEGER PRIMARY KEY) STRICT;\n",
        encoding="utf-8",
    )
    database = Database(tmp_path / "mailer.db")
    try:
        apply_migrations(database, directory, tmp_path / "backups", migration_time())
        (directory / "0002_later.sql").write_text(
            "CREATE TABLE later_table (id INTEGER PRIMARY KEY) STRICT;\n",
            encoding="utf-8",
        )
        from mailer.infra.db import migrator

        def failed_backup(*args: object) -> Path:
            raise ProgrammerError("backup failed")

        monkeypatch.setattr(migrator, "backup_database", failed_backup)

        with pytest.raises(ProgrammerError, match="backup failed"):
            apply_migrations(
                database, directory, tmp_path / "backups", migration_time()
            )

        tables = database.connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'later_table'"
        ).fetchall()
    finally:
        database.close()

    assert tables == []


def test_backup_database_creates_an_integrity_checked_copy(tmp_path: Path) -> None:
    source = Database(tmp_path / "source.db")
    try:
        source.connection.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY) STRICT"
        )
        source.connection.execute("INSERT INTO records(id) VALUES (?)", (1,))
        backup = backup_database(
            source, tmp_path / "backups", migration_time(), "daily"
        )
    finally:
        source.close()
    restored = Database(backup)
    try:
        result = restored.connection.execute("PRAGMA integrity_check").fetchone()
        records = restored.connection.execute("SELECT id FROM records").fetchall()
    finally:
        restored.close()

    assert result is not None
    assert result[0] == "ok"
    assert [row["id"] for row in records] == [1]


def test_process_lock_cannot_be_acquired_twice(tmp_path: Path) -> None:
    first = ProcessLock(tmp_path / "mailer.db")
    second = ProcessLock(tmp_path / "mailer.db")
    first.acquire()
    try:
        with pytest.raises(ProgrammerError, match="already running"):
            second.acquire()
    finally:
        first.close()
        second.close()
