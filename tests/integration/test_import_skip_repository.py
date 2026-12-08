from datetime import UTC, datetime
from pathlib import Path

from mailer.domain.import_types import SkippedRow, SkipReason
from mailer.domain.records import NewCampaign
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.import_skip_repository import SqliteImportSkipRepository
from mailer.infra.db.migrator import apply_migrations

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


def make_repositories(
    tmp_path: Path,
) -> tuple[Database, SqliteCampaignRepository, SqliteImportSkipRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    return (
        database,
        SqliteCampaignRepository(database),
        SqliteImportSkipRepository(database),
    )


def skipped_rows() -> tuple[SkippedRow, ...]:
    return (
        SkippedRow(3, "bad-address", SkipReason.INVALID_EMAIL, "missing_at"),
        SkippedRow(2, "jane@example.com", SkipReason.DUPLICATE, "jane@example.com"),
        SkippedRow(5, "gone@example.com", SkipReason.SUPPRESSED, "gone@example.com"),
    )


def test_import_skips_round_trip_in_row_order(tmp_path: Path) -> None:
    database, campaigns, skips = make_repositories(tmp_path)
    try:
        campaign_id = campaigns.create(
            NewCampaign("December", "list.csv", "Subject", "Body", NOW)
        )
        skips.add_many(campaign_id, skipped_rows())
        stored = skips.list_for_campaign(campaign_id)
    finally:
        database.close()

    assert stored == tuple(sorted(skipped_rows(), key=lambda row: row.row_number))


def test_import_skips_are_scoped_to_their_campaign(tmp_path: Path) -> None:
    database, campaigns, skips = make_repositories(tmp_path)
    try:
        first = campaigns.create(
            NewCampaign("First", "first.csv", "Subject", "Body", NOW)
        )
        second = campaigns.create(
            NewCampaign("Second", "second.csv", "Subject", "Body", NOW)
        )
        skips.add_many(first, skipped_rows())
        second_rows = skips.list_for_campaign(second)
        unknown_rows = skips.list_for_campaign(second)
    finally:
        database.close()

    assert second_rows == ()
    assert unknown_rows == ()


def test_import_skips_add_many_accepts_no_rows(tmp_path: Path) -> None:
    database, campaigns, skips = make_repositories(tmp_path)
    try:
        campaign_id = campaigns.create(
            NewCampaign("December", "list.csv", "Subject", "Body", NOW)
        )
        skips.add_many(campaign_id, ())
        stored = skips.list_for_campaign(campaign_id)
    finally:
        database.close()

    assert stored == ()
