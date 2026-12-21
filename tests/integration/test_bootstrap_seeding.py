from datetime import UTC, datetime
from pathlib import Path

from tests.fakes.system import FakeClock

from mailer.bootstrap import (
    DEFAULT_TEMPLATE_BODY,
    DEFAULT_TEMPLATE_SUBJECT,
    open_database,
    user_config_service,
)
from mailer.config import Settings, settings_from_mapping
from mailer.domain.records import UserRole
from mailer.domain.values import EmailAddress
from mailer.infra.db.template_repository import SqliteTemplateRepository
from mailer.infra.db.user_repository import SqliteUserRepository

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
CLIENT = EmailAddress("client@example.com")
DEVELOPER = EmailAddress("developer@example.com")


def settings_for(
    tmp_path: Path, admin_hash: str = "", account_service_url: str = ""
) -> Settings:
    values = {
        "SEND_TIMEZONE": "UTC",
        "POSTAL_ADDRESS": "1 Main Street, Springfield, IL 62701",
        "COMPANY_NAME": "Claims Co",
        "SENDER_ADDRESS": "sender@send.example.com",
        "REPLY_TO_ADDRESS": "reply@example.com",
        "PUBLIC_BASE_URL": "https://mailer.example.com",
        "UNSUBSCRIBE_SECRET": "unit-test-app-value-0123456789-abcd",
        "CLIENT_EMAIL": "client@example.com",
        "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
        "AWS_REGION": "us-east-1",
        "DATABASE_PATH": str(tmp_path / "mailer.db"),
        "BACKUP_DIRECTORY": str(tmp_path / "backups"),
    }
    if admin_hash:
        values["ADMIN_PASSWORD_HASH"] = admin_hash
    if account_service_url:
        values["ACCOUNT_SERVICE_URL"] = account_service_url
    return settings_from_mapping(values)


def test_open_database_seeds_client_user_and_default_template(
    tmp_path: Path,
) -> None:
    database = open_database(settings_for(tmp_path), FakeClock(NOW))
    try:
        client = SqliteUserRepository(database).get_by_email(CLIENT)
        developer = SqliteUserRepository(database).get_by_email(DEVELOPER)
        template = SqliteTemplateRepository(database).get()
        ping = database.ping()
    finally:
        database.close()

    assert client is not None
    assert client.role is UserRole.CLIENT
    assert developer is None
    assert template is not None
    assert template.subject == DEFAULT_TEMPLATE_SUBJECT
    assert template.body_text == DEFAULT_TEMPLATE_BODY
    assert ping is True


def test_reopening_keeps_edited_template_and_single_client(tmp_path: Path) -> None:
    database = open_database(settings_for(tmp_path), FakeClock(NOW))
    SqliteTemplateRepository(database).save("Edited", "Edited body", NOW)
    database.close()

    reopened = open_database(settings_for(tmp_path), FakeClock(NOW))
    try:
        template = SqliteTemplateRepository(reopened).get()
        rows = reopened.connection.execute(
            "SELECT COUNT(*) AS total FROM users WHERE email = ?",
            (CLIENT.value,),
        ).fetchone()
    finally:
        reopened.close()

    assert template is not None
    assert template.subject == "Edited"
    assert rows is not None
    assert int(rows["total"]) == 1


def test_developer_is_seeded_only_with_a_password_hash(tmp_path: Path) -> None:
    database = open_database(settings_for(tmp_path, "hash-one"), FakeClock(NOW))
    database.close()
    reopened = open_database(settings_for(tmp_path, "hash-two"), FakeClock(NOW))
    try:
        developer = SqliteUserRepository(reopened).get_by_email(DEVELOPER)
    finally:
        reopened.close()

    assert developer is not None
    assert developer.role is UserRole.DEVELOPER
    assert developer.password_hash == "hash-two"


def test_account_gate_mode_seeds_no_placeholder_identity(tmp_path: Path) -> None:
    settings = settings_for(
        tmp_path, account_service_url="https://accounts.example.test"
    )
    database = open_database(settings, FakeClock(NOW))
    try:
        client = SqliteUserRepository(database).get_by_email(CLIENT)
        config = user_config_service(settings, database, FakeClock(NOW)).current()
        template = SqliteTemplateRepository(database).get()
    finally:
        database.close()
    assert client is None
    assert config is None
    assert template is not None
