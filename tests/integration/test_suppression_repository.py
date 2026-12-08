from datetime import UTC, datetime
from pathlib import Path

from mailer.domain.ports import SuppressionRepository
from mailer.domain.records import NewCampaign, SuppressionReason
from mailer.domain.values import EmailAddress
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository


def test_suppression_repository_adds_and_contains_address(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, 34, 56, tzinfo=UTC)
    try:
        added = repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            created_at,
            None,
        )
        contained = repository.contains(EmailAddress("jane@example.com"))
        missing = repository.contains(EmailAddress("john@example.com"))
    finally:
        database.close()

    assert added is True
    assert contained is True
    assert missing is False


def test_suppression_repository_never_overwrites_existing_address(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    campaigns = SqliteCampaignRepository(database)
    first_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    second_at = datetime(2026, 12, 9, 12, tzinfo=UTC)
    try:
        campaign_id = campaigns.create(
            NewCampaign("December", "claims.csv", "Subject", "Body", first_at)
        )
        first = repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            first_at,
            None,
        )
        second = repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.MANUAL,
            second_at,
            campaign_id,
        )
        found = repository.search("jane", 10, 0)
    finally:
        database.close()

    assert first is True
    assert second is False
    assert len(found) == 1
    assert found[0].reason is SuppressionReason.UNSUBSCRIBED
    assert found[0].created_at == first_at
    assert found[0].source_campaign_id is None


def test_suppression_repository_records_source_campaign(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    campaigns = SqliteCampaignRepository(database)
    created_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        campaign_id = campaigns.create(
            NewCampaign("December", "claims.csv", "Subject", "Body", created_at)
        )
        added = repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.COMPLAINT,
            created_at,
            campaign_id,
        )
        found = repository.search("jane@example.com", 10, 0)
    finally:
        database.close()

    assert added is True
    assert len(found) == 1
    assert found[0].source_campaign_id == campaign_id
    assert found[0].reason is SuppressionReason.COMPLAINT


def test_suppression_repository_filters_only_suppressed_addresses(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.HARD_BOUNCE,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("john@example.com"),
            SuppressionReason.MANUAL,
            created_at,
            None,
        )
        filtered = repository.filter_suppressed(
            (
                EmailAddress("john@example.com"),
                EmailAddress("jane@example.com"),
                EmailAddress("jane@example.com"),
                EmailAddress("amy@example.com"),
            )
        )
        empty = repository.filter_suppressed(())
    finally:
        database.close()

    assert filtered == frozenset(
        {EmailAddress("jane@example.com"), EmailAddress("john@example.com")}
    )
    assert empty == frozenset()


def test_suppression_repository_filters_across_chunk_boundary(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    addresses = tuple(
        EmailAddress(f"person{index}@example.com") for index in range(600)
    )
    try:
        repository.add(
            EmailAddress("person0@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("person599@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            created_at,
            None,
        )
        filtered = repository.filter_suppressed(addresses)
    finally:
        database.close()

    assert filtered == frozenset(
        {
            EmailAddress("person0@example.com"),
            EmailAddress("person599@example.com"),
        }
    )


def test_suppression_repository_searches_substrings_in_email_order(
    tmp_path: Path,
) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        repository.add(
            EmailAddress("zoe@example.com"),
            SuppressionReason.MANUAL,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("amy@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("amy@other.example.com"),
            SuppressionReason.HARD_BOUNCE,
            created_at,
            None,
        )
        all_rows = repository.search("", 10, 0)
        example_rows = repository.search("@example.com", 10, 0)
        page = repository.search("", 2, 1)
        no_match = repository.search("missing", 10, 0)
        wildcard = repository.search("%", 10, 0)
    finally:
        database.close()

    assert tuple(row.email.value for row in all_rows) == (
        "amy@example.com",
        "amy@other.example.com",
        "zoe@example.com",
    )
    assert tuple(row.email.value for row in example_rows) == (
        "amy@example.com",
        "zoe@example.com",
    )
    assert tuple(row.email.value for row in page) == (
        "amy@other.example.com",
        "zoe@example.com",
    )
    assert no_match == ()
    assert wildcard == ()


def test_suppression_repository_counts_addresses(tmp_path: Path) -> None:
    database, repository = repository_for(tmp_path)
    created_at = datetime(2026, 12, 8, 12, tzinfo=UTC)
    try:
        empty_count = repository.count()
        repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("john@example.com"),
            SuppressionReason.MANUAL,
            created_at,
            None,
        )
        repository.add(
            EmailAddress("jane@example.com"),
            SuppressionReason.MANUAL,
            created_at,
            None,
        )
        count = repository.count()
    finally:
        database.close()

    expected_count = 2
    assert empty_count == 0
    assert count == expected_count


def repository_for(tmp_path: Path) -> tuple[Database, SuppressionRepository]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, SqliteSuppressionRepository(database)
