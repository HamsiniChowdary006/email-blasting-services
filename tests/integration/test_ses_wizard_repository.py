from datetime import UTC, datetime
from pathlib import Path

from mailer.domain.ses_setup import SesWizardState
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.ses_wizard_repository import SqliteSesWizardRepository

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def migrated_database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    return database


def test_wizard_state_defaults_and_round_trips(tmp_path: Path) -> None:
    database = migrated_database(tmp_path)
    try:
        repository = SqliteSesWizardRepository(database)
        assert repository.get() == SesWizardState()

        saved = SesWizardState(
            current_step=4,
            region="ap-south-1",
            sending_subdomain="send.example.com",
            test_inbox="tester@example.org",
            website_url="https://example.com",
            production_requested_at=NOW,
            simulator_success_at=NOW,
            simulator_error_code="Throttling",
        )
        repository.save(saved, NOW)

        assert repository.get() == saved
        repository.save(SesWizardState(current_step=6), NOW)
        assert repository.get() == SesWizardState(current_step=6)
    finally:
        database.close()
