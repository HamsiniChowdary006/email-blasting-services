from datetime import UTC, datetime
from pathlib import Path

from tests.fakes.system import FakeClock
from tests.fakes.user_config import sample_draft, sample_user_config
from tests.fakes.web_env import web_settings

from mailer.bootstrap import open_database, user_config_service
from mailer.config import settings_from_mapping
from mailer.domain.errors import Ok
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.user_config_repository import SqliteUserConfigRepository

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
MIGRATIONS = Path("src/mailer/infra/db/migrations")
SEEDED_CAP = 300
EDITED_CAP = 42


def migrated_database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(database, MIGRATIONS, tmp_path / "backups", NOW)
    return database


def test_user_config_repository_round_trip(tmp_path: Path) -> None:
    repository = SqliteUserConfigRepository(migrated_database(tmp_path))
    config = sample_user_config(
        daily_cap="125", ses_access_key_id="AKIAIOSFODNN7EXAMPLE"
    )

    assert repository.get() is None
    repository.save(config, NOW)
    assert repository.get() == config

    updated = sample_user_config(business_name="Renamed Co", daily_cap="200")
    repository.save(updated, NOW)
    assert repository.get() == updated


def test_user_config_table_has_no_secret_column(tmp_path: Path) -> None:
    database = migrated_database(tmp_path)

    rows = database.connection.execute(
        "SELECT name FROM pragma_table_info('user_config')"
    ).fetchall()
    columns = {str(row[0]) for row in rows}

    assert columns
    assert not any("secret" in column for column in columns)


def test_environment_seeds_first_run_then_database_wins(tmp_path: Path) -> None:
    settings = web_settings(tmp_path)
    database = open_database(settings, FakeClock(NOW))
    service = user_config_service(settings, database)

    seeded = service.current()
    assert seeded is not None
    assert seeded.business_name == "Claims Co"
    assert seeded.from_address.value == "sender@send.example.com"
    assert seeded.daily_cap.value == SEEDED_CAP

    saved = service.save(
        sample_draft(business_name="Edited In App", daily_cap="42"), "", False
    )
    assert isinstance(saved, Ok)
    changed_env = settings_from_mapping(
        {
            "SEND_TIMEZONE": "UTC",
            "POSTAL_ADDRESS": "9 Other Street, Elsewhere, IL 60000",
            "COMPANY_NAME": "Environment Rename",
            "SENDER_ADDRESS": "sender@send.example.com",
            "REPLY_TO_ADDRESS": "reply@example.com",
            "PUBLIC_BASE_URL": "https://mailer.example.com",
            "UNSUBSCRIBE_SECRET": "unit-test-app-value-0123456789-abcd",
            "CLIENT_EMAIL": "client@example.com",
            "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
            "AWS_REGION": "eu-west-1",
            "DATABASE_PATH": str(tmp_path / "mailer.db"),
            "BACKUP_DIRECTORY": str(tmp_path / "backups"),
            "DAILY_CAP": "299",
            "RAMP_CAPS": "50,100,299",
        }
    )
    reopened = open_database(changed_env, FakeClock(NOW))
    current = user_config_service(changed_env, reopened).current()

    assert current is not None
    assert current.business_name == "Edited In App"
    assert current.ses_region.value == "us-east-1"
    assert current.daily_cap.value == EDITED_CAP
