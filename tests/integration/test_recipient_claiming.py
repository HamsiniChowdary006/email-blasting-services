from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.fakes.messages import address

from mailer.domain.records import (
    AttemptOutcome,
    AttemptResult,
    CampaignStatus,
    ClaimRequest,
    ListType,
    NewCampaign,
    NewRecipient,
    SuppressionReason,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, ProviderMessageId
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository

DAY_START = datetime(2026, 3, 2, tzinfo=UTC)
DAY_END = DAY_START + timedelta(days=1)
DUE = datetime(2026, 3, 2, 8, tzinfo=UTC)


def test_reschedule_moves_only_scheduled_recipients(tmp_path: Path) -> None:
    database, recipients, campaign_id = scheduled_campaign(tmp_path, 3)
    rows = recipients.list_for_campaign(campaign_id)
    claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
    later = DUE + timedelta(hours=3)
    try:
        recipients.reschedule(tuple((row.id, later) for row in rows))
        moved = {row.id: row for row in recipients.list_for_campaign(campaign_id)}
    finally:
        database.close()

    claimed_id = claim.claimed[0].recipient.id
    assert moved[claimed_id].status is RecipientStatus.SENDING
    assert moved[claimed_id].send_at == DUE
    for row in rows:
        if row.id != claimed_id:
            assert moved[row.id].send_at == later
            assert moved[row.id].status is RecipientStatus.SCHEDULED


def test_count_claimed_between_uses_half_open_claimed_range(tmp_path: Path) -> None:
    database, recipients, campaign_id = scheduled_campaign(tmp_path, 3)
    try:
        recipients.claim_due(ClaimRequest(DUE, 2, DAY_START, DAY_END, 10))
        at_start = recipients.count_claimed_between(DUE, DUE + timedelta(hours=1))
        before = recipients.count_claimed_between(DUE - timedelta(hours=1), DUE)
        after = recipients.count_claimed_between(
            DUE + timedelta(seconds=1), DUE + timedelta(hours=2)
        )
        campaign_rows = recipients.list_for_campaign(campaign_id)
    finally:
        database.close()

    expected_claimed = 2
    assert at_start == expected_claimed
    assert before == 0
    assert after == 0
    assert len(campaign_rows) == expected_claimed + 1


def test_count_claimed_between_excludes_retry_scheduled_recipients(
    tmp_path: Path,
) -> None:
    database, recipients, campaign_id = scheduled_campaign(tmp_path, 2)
    try:
        claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
        claimed = claim.claimed[0]
        recipients.finish_attempt(
            AttemptResult(
                claimed.attempt_id,
                AttemptOutcome.TRANSIENT_ERROR,
                DUE,
                RecipientStatus.SCHEDULED,
                "Throttling",
                None,
                DUE + timedelta(minutes=2),
            )
        )
        count = recipients.count_claimed_between(DAY_START, DAY_END)
        row = recipients.get(claimed.recipient.id)
    finally:
        database.close()

    assert count == 0
    assert row is not None
    assert row.attempt_count == 1
    assert row.claimed_at == DUE


def test_claim_due_marks_suppressed_without_consuming_cap(tmp_path: Path) -> None:
    database, recipients, campaign_id = scheduled_campaign(tmp_path, 2)
    suppressions = SqliteSuppressionRepository(database)
    rows = recipients.list_for_campaign(campaign_id)
    try:
        suppressions.add(
            rows[0].email, SuppressionReason.UNSUBSCRIBED, DUE, campaign_id
        )
        claim = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 1))
        refreshed = {row.id: row for row in recipients.list_for_campaign(campaign_id)}
    finally:
        database.close()

    assert claim.suppressed == (rows[0].id,)
    assert len(claim.claimed) == 1
    assert refreshed[rows[0].id].status is RecipientStatus.SUPPRESSED


def test_finish_attempt_configuration_error_keeps_attempt_count(
    tmp_path: Path,
) -> None:
    database, recipients, campaign_id = scheduled_campaign(tmp_path, 1)
    try:
        claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
        claimed = claim.claimed[0]
        recipients.finish_attempt(
            AttemptResult(
                claimed.attempt_id,
                AttemptOutcome.CONFIGURATION_ERROR,
                DUE,
                RecipientStatus.SCHEDULED,
                "SendingPausedException",
                None,
                DUE,
            )
        )
        row = recipients.get(claimed.recipient.id)
        sent_claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
        recipients.finish_attempt(
            AttemptResult(
                sent_claim.claimed[0].attempt_id,
                AttemptOutcome.SENT,
                DUE,
                RecipientStatus.SENT,
                None,
                ProviderMessageId("provider-1"),
            )
        )
        sent_row = recipients.get(claimed.recipient.id)
    finally:
        database.close()

    assert row is not None
    assert row.attempt_count == 0
    assert row.status is RecipientStatus.SCHEDULED
    assert sent_row is not None
    assert sent_row.attempt_count == 1
    assert sent_row.provider_message_id == ProviderMessageId("provider-1")


def scheduled_campaign(
    tmp_path: Path, count: int
) -> tuple[Database, SqliteRecipientRepository, CampaignId]:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    campaigns = SqliteCampaignRepository(database)
    recipients = SqliteRecipientRepository(database)
    campaign_id = campaigns.create(
        NewCampaign("March", "march.csv", "Hello", "Body", DUE)
    )
    recipients.add_many(
        campaign_id,
        tuple(
            NewRecipient(address(f"user{index}@example.com"), ListType.COLD)
            for index in range(count)
        ),
    )
    rows = recipients.list_for_campaign(campaign_id)
    recipients.schedule(tuple((row.id, DUE) for row in rows))
    campaigns.set_status(campaign_id, CampaignStatus.SCHEDULED)
    return database, recipients, campaign_id
