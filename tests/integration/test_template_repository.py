from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from mailer.domain.ports import TemplateRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.template_repository import SqliteTemplateRepository


def test_template_repository_returns_none_before_first_save(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        template = repository.get()
    finally:
        database.close()

    assert template is None


def test_template_repository_saves_and_gets_template(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    saved_at = datetime(2026, 12, 8, 12, 34, 56, 789, tzinfo=UTC)
    try:
        repository.save("Hello {{first_name}}", "Body text", saved_at)
        template = repository.get()
    finally:
        database.close()

    assert template is not None
    assert template.subject == "Hello {{first_name}}"
    assert template.body_text == "Body text"
    assert template.updated_at == saved_at.replace(microsecond=0)


def test_template_repository_replaces_the_singleton_template(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    first_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    second_at = first_at + timedelta(days=1)
    try:
        repository.save("First", "First body", first_at)
        repository.save("Second", "Second body", second_at)
        template = repository.get()
        rows = database.connection.execute(
            "SELECT COUNT(*) AS count FROM template"
        ).fetchone()
    finally:
        database.close()

    assert template is not None
    assert template.subject == "Second"
    assert template.body_text == "Second body"
    assert template.updated_at == second_at
    assert rows is not None
    assert int(rows["count"]) == 1


def test_template_repository_stores_updated_at_in_utc(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    saved_at = datetime(2026, 12, 8, 17, 30, tzinfo=timezone(timedelta(hours=5)))
    try:
        repository.save("Subject", "Body", saved_at)
        template = repository.get()
    finally:
        database.close()

    assert template is not None
    assert template.updated_at == datetime(2026, 12, 8, 12, 30, tzinfo=UTC)


def repository_for(tmp_path: Path) -> tuple[Database, TemplateRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, SqliteTemplateRepository(database)
