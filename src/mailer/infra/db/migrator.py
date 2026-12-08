import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from mailer.domain.errors import ProgrammerError
from mailer.infra.db.backup import backup_database
from mailer.infra.db.database import Database


def apply_migrations(
    database: Database, directory: Path, backup_directory: Path, now: datetime
) -> None:
    migrations = migration_files(directory)
    has_existing_schema = database_has_schema(database)
    prepare_migration_table(database)
    verify_applied_migrations(database, migrations)
    pending = pending_migrations(database, migrations)
    if pending and has_existing_schema:
        backup_database(database, backup_directory, now, "pre-migration")
    for path in pending:
        apply_migration(database, path, now)


def migration_files(directory: Path) -> tuple[Path, ...]:
    return tuple(sorted(directory.glob("[0-9][0-9][0-9][0-9]_*.sql")))


def prepare_migration_table(database: Database) -> None:
    with database.transaction():
        database.connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, "
            "name TEXT NOT NULL, checksum TEXT NOT NULL, "
            "applied_at TEXT NOT NULL) STRICT"
        )


def database_has_schema(database: Database) -> bool:
    row = database.connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1"
    ).fetchone()
    return row is not None


def verify_applied_migrations(database: Database, migrations: tuple[Path, ...]) -> None:
    known = {migration_version(path): path for path in migrations}
    rows = database.connection.execute(
        "SELECT version, checksum FROM schema_migrations"
    ).fetchall()
    for row in rows:
        version = str(row["version"])
        path = known.get(version)
        if path is None:
            raise ProgrammerError("Database migration version is newer than this code.")
        if str(row["checksum"]) != migration_checksum(path):
            raise ProgrammerError("Applied migration checksum differs from its file.")


def pending_migrations(
    database: Database, migrations: tuple[Path, ...]
) -> tuple[Path, ...]:
    applied = {
        str(row["version"])
        for row in database.connection.execute("SELECT version FROM schema_migrations")
    }
    return tuple(path for path in migrations if migration_version(path) not in applied)


def apply_migration(database: Database, path: Path, now: datetime) -> None:
    sql = path.read_text(encoding="utf-8")
    with database.transaction():
        for statement in sql_statements(sql):
            database.connection.execute(statement)
        database.connection.execute(
            "INSERT INTO schema_migrations(version, name, checksum, applied_at) "
            "VALUES (?, ?, ?, ?)",
            (
                migration_version(path),
                path.stem,
                migration_checksum(path),
                utc_timestamp(now),
            ),
        )


def sql_statements(script: str) -> tuple[str, ...]:
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer)
            buffer = ""
    if buffer.strip():
        raise ProgrammerError("Migration SQL is incomplete.")
    return tuple(statements)


def migration_version(path: Path) -> str:
    return path.name.split("_", maxsplit=1)[0]


def migration_checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ProgrammerError("Migration timestamps must be aware.")
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
