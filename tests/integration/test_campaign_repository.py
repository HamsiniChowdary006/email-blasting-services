from datetime import UTC, datetime, timedelta
from pathlib import Path

from mailer.domain.records import CampaignStatus, NewCampaign
from mailer.domain.values import CampaignId
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations


def test_campaign_repository_creates_and_gets_campaign(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, 34, 56, 789, tzinfo=UTC)
    try:
        campaign_id = repository.create(
            NewCampaign("December claims", "claims.csv", "Subject", "Body", created_at)
        )
        campaign = repository.get(campaign_id)
    finally:
        database.close()

    assert campaign is not None
    assert campaign.id == campaign_id
    assert campaign.created_at == created_at.replace(microsecond=0)
    assert campaign.status is CampaignStatus.DRAFT
    assert campaign.total == 0
    assert campaign.subject_snapshot == "Subject"


def test_campaign_repository_returns_none_for_missing_campaign(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        campaign = repository.get(CampaignId(999))
    finally:
        database.close()

    assert campaign is None


def test_campaign_repository_updates_status(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        campaign_id = repository.create(
            new_campaign("first", datetime(2026, 1, 1, tzinfo=UTC))
        )
        repository.set_status(campaign_id, CampaignStatus.PAUSED)
        campaign = repository.get(campaign_id)
    finally:
        database.close()

    assert campaign is not None
    assert campaign.status is CampaignStatus.PAUSED


def test_campaign_repository_lists_most_recent_campaigns_first(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    try:
        first = repository.create(new_campaign("first", start))
        second = repository.create(new_campaign("second", start + timedelta(minutes=1)))
        third = repository.create(new_campaign("third", start + timedelta(minutes=2)))
        recent = repository.list_recent(2)
    finally:
        database.close()

    assert tuple(campaign.id for campaign in recent) == (third, second)
    assert first not in tuple(campaign.id for campaign in recent)


def test_campaign_repository_returns_empty_recent_list(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    try:
        recent = repository.list_recent(10)
    finally:
        database.close()

    assert recent == ()


def repository_for(tmp_path: Path) -> tuple[Database, SqliteCampaignRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, SqliteCampaignRepository(database)


def new_campaign(name: str, created_at: datetime) -> NewCampaign:
    return NewCampaign(name, f"{name}.csv", "Subject", "Body", created_at)
