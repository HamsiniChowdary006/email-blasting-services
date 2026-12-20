from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.fakes.campaigns import make_campaign_env
from tests.fakes.system import FakeClock

from mailer.application.campaigns_dashboard import dashboard
from mailer.domain.guard import GuardConfig, GuardCounts, evaluate_guard
from mailer.domain.records import CampaignStatus
from mailer.domain.states import RecipientStatus
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.db.template_repository import SqliteTemplateRepository
from mailer.infra.db.user_config_repository import SqliteUserConfigRepository
from mailer.resources import migrations_directory
from mailer.seed_demo import guard_issues, seed_demo_data

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
EXPECTED_CAMPAIGNS = 5
EXPECTED_CONTACTS = 425
EXPECTED_SUPPRESSIONS = 13
EXPECTED_CAP = 300
EXPECTED_SENT_TODAY = 40
EXPECTED_SCHEDULED = 60
EXPECTED_PLANNED_TODAY = 85
EXPECTED_SENT_WEEK = 137
EXPECTED_BOUNCED_WEEK = 3


def seeded_database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "claims-mailer.db")
    apply_migrations(database, migrations_directory(), tmp_path / "backups", NOW)
    seed_demo_data(database, NOW)
    return database


def test_seed_populates_full_demo_state_idempotently(tmp_path: Path) -> None:
    database = seeded_database(tmp_path)
    summary = seed_demo_data(database, NOW)
    campaigns = SqliteCampaignRepository(database).list_recent(20)
    assert summary.campaigns == EXPECTED_CAMPAIGNS
    assert summary.contacts == EXPECTED_CONTACTS
    assert summary.suppressions == EXPECTED_SUPPRESSIONS
    assert len(campaigns) == EXPECTED_CAMPAIGNS
    statuses = {campaign.status for campaign in campaigns}
    assert statuses == {
        CampaignStatus.COMPLETED,
        CampaignStatus.SCHEDULED,
        CampaignStatus.PAUSED,
        CampaignStatus.DRAFT,
    }
    config = SqliteUserConfigRepository(database).get()
    assert config is not None
    assert config.business_name == "Demo Business"
    assert config.daily_cap.value == EXPECTED_CAP
    template = SqliteTemplateRepository(database).get()
    assert template is not None
    assert "{{first_name}}" in template.body_text
    assert SqliteSuppressionRepository(database).count() == EXPECTED_SUPPRESSIONS
    state = SqliteAppStateRepository(database).get()
    assert state.paused is False
    assert state.paused_by_guard is False


def test_seeded_dashboard_numbers_are_alive_and_consistent(
    tmp_path: Path,
) -> None:
    database = seeded_database(tmp_path)
    env = make_campaign_env()
    deps = replace(
        env.deps,
        campaigns=SqliteCampaignRepository(database),
        recipients=SqliteRecipientRepository(database),
        suppressions=SqliteSuppressionRepository(database),
        template=SqliteTemplateRepository(database),
        app_state=SqliteAppStateRepository(database),
        audit=SqliteAuditRepository(database),
        clock=FakeClock(NOW),
    )
    data = dashboard(deps)
    assert data.campaign is not None
    assert data.campaign.name == "Seasonal offer (demo)"
    assert data.counts[RecipientStatus.SENT] == EXPECTED_SENT_TODAY
    assert data.counts[RecipientStatus.SCHEDULED] == EXPECTED_SCHEDULED
    assert data.today_claimed == EXPECTED_SENT_TODAY
    assert data.today_planned == EXPECTED_PLANNED_TODAY
    assert data.draft is not None
    assert data.recent
    assert all(
        row.email.value.endswith("@demo-contacts.example.com") for row in data.recent
    )


def test_seeded_rates_stay_below_auto_pause_thresholds(
    tmp_path: Path,
) -> None:
    database = seeded_database(tmp_path)
    recipients = SqliteRecipientRepository(database)
    counts = recipients.outcome_counts_between(NOW - timedelta(days=7), NOW)
    guard_counts = GuardCounts(
        sent=counts.get(RecipientStatus.SENT, 0),
        bounced=counts.get(RecipientStatus.BOUNCED, 0),
        complained=counts.get(RecipientStatus.COMPLAINED, 0),
    )
    assert guard_counts.sent == EXPECTED_SENT_WEEK
    assert guard_counts.bounced == EXPECTED_BOUNCED_WEEK
    assert guard_counts.complained == 0
    assert evaluate_guard(guard_counts, GuardConfig()) is None


def test_guard_refuses_production_like_config() -> None:
    local = {
        "SERVICE_ALLOW_DEMO_SEED": "true",
        "CLAIMS_MAILER_GATEWAY": "fake",
        "CLAIMS_MAILER_ACCOUNT_SERVICE_URL": "http://127.0.0.1:8100",
    }
    assert guard_issues(local) == ()
    assert guard_issues({**local, "CLAIMS_MAILER_GATEWAY": "ses"})
    assert guard_issues(
        {k: v for k, v in local.items() if k != "CLAIMS_MAILER_GATEWAY"}
    )
    assert guard_issues(
        {
            **local,
            "CLAIMS_MAILER_ACCOUNT_SERVICE_URL": "https://accounts.example.com",
        }
    )
    without_flag = dict(local)
    del without_flag["SERVICE_ALLOW_DEMO_SEED"]
    assert guard_issues(without_flag)
