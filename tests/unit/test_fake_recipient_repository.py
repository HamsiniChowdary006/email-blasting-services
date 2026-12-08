from datetime import UTC, datetime, timedelta

import pytest
from tests.fakes.messages import address
from tests.fakes.repositories import (
    FakeCampaignRepository,
    FakeRecipientRepository,
    FakeSuppressionRepository,
)

from mailer.domain.errors import ProgrammerError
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

DAY_START = datetime(2026, 3, 2, tzinfo=UTC)
DAY_END = DAY_START + timedelta(days=1)
DUE = datetime(2026, 3, 2, 8, tzinfo=UTC)


def test_fake_claim_due_claims_due_recipients_in_send_order() -> None:
    recipients, campaign_id = scheduled_recipients(3)
    rows = recipients.list_for_campaign(campaign_id)
    recipients.reschedule(((rows[0].id, DUE + timedelta(hours=1)), (rows[1].id, DUE)))

    claim = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 10))

    assert tuple(item.recipient.id for item in claim.claimed) == (
        rows[1].id,
        rows[2].id,
    )
    assert claim.suppressed == ()
    claimed_row = recipients.get(rows[1].id)
    assert claimed_row is not None
    assert claimed_row.status is RecipientStatus.SENDING
    assert claimed_row.claimed_at == DUE
    assert claim.claimed[0].recipient.status is RecipientStatus.SCHEDULED


def test_fake_claim_due_enforces_daily_cap_across_claims() -> None:
    recipients, campaign_id = scheduled_recipients(3)

    first = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 2))
    second = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 2))

    day_cap = 2
    assert len(first.claimed) == day_cap
    assert second.claimed == ()
    assert recipients.count_claimed_between(DAY_START, DAY_END) == day_cap
    assert recipients.list_for_campaign(campaign_id)[2].status is (
        RecipientStatus.SCHEDULED
    )


def test_fake_claim_due_marks_suppressed_without_consuming_cap() -> None:
    campaigns = FakeCampaignRepository()
    suppressions = FakeSuppressionRepository()
    recipients = FakeRecipientRepository(campaigns, suppressions)
    campaign_id = add_scheduled_campaign(campaigns, recipients, 2)
    rows = recipients.list_for_campaign(campaign_id)
    suppressions.add(rows[0].email, SuppressionReason.UNSUBSCRIBED, DUE, campaign_id)

    claim = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 1))

    assert claim.suppressed == (rows[0].id,)
    assert len(claim.claimed) == 1
    suppressed_row = recipients.get(rows[0].id)
    assert suppressed_row is not None
    assert suppressed_row.status is RecipientStatus.SUPPRESSED


def test_fake_claim_due_skips_recipients_of_unscheduled_campaigns() -> None:
    campaigns = FakeCampaignRepository()
    recipients = FakeRecipientRepository(campaigns, FakeSuppressionRepository())
    campaign_id = campaigns.create(
        NewCampaign("Draft", "draft.csv", "Hello", "Body", DUE)
    )
    recipients.add_many(
        campaign_id,
        (NewRecipient(address("user0@example.com"), ListType.COLD),),
    )
    row = recipients.list_for_campaign(campaign_id)[0]
    recipients.schedule(((row.id, DUE),))

    claim = recipients.claim_due(ClaimRequest(DUE, 5, DAY_START, DAY_END, 10))

    assert claim.claimed == ()


def test_fake_finish_attempt_counts_attempts_like_sql() -> None:
    recipients, campaign_id = scheduled_recipients(1)
    claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
    claimed = claim.claimed[0]

    recipients.finish_attempt(
        AttemptResult(
            claimed.attempt_id,
            AttemptOutcome.CONFIGURATION_ERROR,
            DUE,
            RecipientStatus.SCHEDULED,
            "Paused",
            None,
            DUE,
        )
    )
    after_config = recipients.get(claimed.recipient.id)
    second = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
    recipients.finish_attempt(
        AttemptResult(
            second.claimed[0].attempt_id,
            AttemptOutcome.SENT,
            DUE,
            RecipientStatus.SENT,
            None,
            ProviderMessageId("provider-1"),
        )
    )
    after_sent = recipients.get(claimed.recipient.id)

    assert after_config is not None
    assert after_config.attempt_count == 0
    assert after_sent is not None
    assert after_sent.attempt_count == 1
    assert after_sent.sent_at == DUE
    assert after_sent.provider_message_id == ProviderMessageId("provider-1")
    assert campaign_id == after_sent.campaign_id


def test_fake_finish_attempt_rejects_finished_attempt() -> None:
    recipients, _campaign_id = scheduled_recipients(1)
    claim = recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
    result = AttemptResult(
        claim.claimed[0].attempt_id,
        AttemptOutcome.SENT,
        DUE,
        RecipientStatus.SENT,
    )
    recipients.finish_attempt(result)

    with pytest.raises(ProgrammerError):
        recipients.finish_attempt(result)


def test_fake_mark_stale_moves_sending_to_needs_review() -> None:
    recipients, campaign_id = scheduled_recipients(3)
    recipients.claim_due(ClaimRequest(DUE, 2, DAY_START, DAY_END, 10))

    moved = recipients.mark_stale_sending_for_review(DUE)

    claimed_count = 2
    assert moved == claimed_count
    statuses = tuple(row.status for row in recipients.list_for_campaign(campaign_id))
    assert statuses.count(RecipientStatus.NEEDS_REVIEW) == claimed_count
    assert statuses.count(RecipientStatus.SCHEDULED) == 1


def test_fake_reschedule_ignores_non_scheduled_recipients() -> None:
    recipients, campaign_id = scheduled_recipients(2)
    rows = recipients.list_for_campaign(campaign_id)
    recipients.claim_due(ClaimRequest(DUE, 1, DAY_START, DAY_END, 10))
    later = DUE + timedelta(hours=2)

    recipients.reschedule(tuple((row.id, later) for row in rows))

    refreshed = {row.id: row for row in recipients.list_for_campaign(campaign_id)}
    assert refreshed[rows[0].id].send_at == DUE
    assert refreshed[rows[1].id].send_at == later


def scheduled_recipients(
    count: int,
) -> tuple[FakeRecipientRepository, CampaignId]:
    campaigns = FakeCampaignRepository()
    recipients = FakeRecipientRepository(campaigns, FakeSuppressionRepository())
    return recipients, add_scheduled_campaign(campaigns, recipients, count)


def add_scheduled_campaign(
    campaigns: FakeCampaignRepository,
    recipients: FakeRecipientRepository,
    count: int,
) -> CampaignId:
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
    return campaign_id
