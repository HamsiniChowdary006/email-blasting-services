from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.ports import CampaignRepository, SuppressionRepository
from mailer.domain.records import (
    AttemptOutcome,
    AttemptResult,
    CampaignStatus,
    ClaimedRecipient,
    ClaimOutcome,
    ClaimRequest,
    NewRecipient,
    Recipient,
    TransitionRequest,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, RecipientId, SendAttemptId

CLAIMED_STATUSES = frozenset(
    {
        RecipientStatus.SENDING,
        RecipientStatus.SENT,
        RecipientStatus.NEEDS_REVIEW,
        RecipientStatus.BOUNCED,
        RecipientStatus.COMPLAINED,
    }
)
COUNTED_ATTEMPT_OUTCOMES = frozenset(
    {
        AttemptOutcome.SENT,
        AttemptOutcome.TRANSIENT_ERROR,
        AttemptOutcome.PERMANENT_ERROR,
    }
)


class FakeRecipientRepository:
    def __init__(
        self,
        campaigns: CampaignRepository | None = None,
        suppressions: SuppressionRepository | None = None,
    ) -> None:
        self.recipients: dict[RecipientId, Recipient] = {}
        self.next_id = 1
        self.campaigns = campaigns
        self.suppressions = suppressions
        self.attempts: dict[SendAttemptId, RecipientId] = {}
        self.finished_attempts: set[SendAttemptId] = set()
        self.next_attempt_id = 1

    def add_many(self, campaign_id: CampaignId, rows: Sequence[NewRecipient]) -> None:
        for row in rows:
            recipient_id = RecipientId(self.next_id)
            self.next_id += 1
            self.recipients[recipient_id] = Recipient(
                recipient_id,
                campaign_id,
                row.email,
                row.first_name,
                row.last_name,
                row.company,
                row.list_type,
                RecipientStatus.PENDING,
                None,
                None,
                0,
                None,
                None,
                None,
            )

    def get(self, recipient_id: RecipientId) -> Recipient | None:
        return self.recipients.get(recipient_id)

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[Recipient, ...]:
        return tuple(
            row for row in self.recipients.values() if row.campaign_id == campaign_id
        )

    def count_by_status(self, campaign_id: CampaignId) -> Mapping[RecipientStatus, int]:
        counts: dict[RecipientStatus, int] = {}
        for row in self.list_for_campaign(campaign_id):
            counts[row.status] = counts.get(row.status, 0) + 1
        return counts

    def planned_send_times(
        self, start: datetime, end: datetime
    ) -> tuple[datetime, ...]:
        return tuple(
            row.send_at
            for row in self.recipients.values()
            if row.send_at is not None and start <= row.send_at < end
        )

    def schedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None:
        for recipient_id, send_at in assignments:
            row = self.recipients[recipient_id]
            if row.status is RecipientStatus.PENDING:
                self.recipients[recipient_id] = replace(
                    row, status=RecipientStatus.SCHEDULED, send_at=send_at
                )

    def reschedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None:
        for recipient_id, send_at in assignments:
            row = self.recipients.get(recipient_id)
            if row is not None and row.status is RecipientStatus.SCHEDULED:
                self.recipients[recipient_id] = replace(row, send_at=send_at)

    def count_claimed_between(self, start: datetime, end: datetime) -> int:
        return sum(
            row.status in CLAIMED_STATUSES
            and row.claimed_at is not None
            and start <= row.claimed_at < end
            for row in self.recipients.values()
        )

    def outcome_counts_between(
        self, start: datetime, end: datetime
    ) -> dict[RecipientStatus, int]:
        counts: dict[RecipientStatus, int] = {}
        for row in self.recipients.values():
            if (
                row.status
                in (
                    RecipientStatus.SENT,
                    RecipientStatus.BOUNCED,
                    RecipientStatus.COMPLAINED,
                )
                and row.claimed_at is not None
                and start <= row.claimed_at < end
            ):
                counts[row.status] = counts.get(row.status, 0) + 1
        return counts

    def transition(self, request: TransitionRequest) -> bool:
        row = self.recipients.get(request.recipient_id)
        if row is None or row.status != request.expected_from:
            return False
        self.recipients[row.id] = Recipient(
            row.id,
            row.campaign_id,
            row.email,
            row.first_name,
            row.last_name,
            row.company,
            row.list_type,
            request.to,
            request.send_at,
            row.claimed_at,
            row.attempt_count,
            row.last_error_code,
            row.provider_message_id,
            row.sent_at,
        )
        return True

    def claim_due(self, request: ClaimRequest) -> ClaimOutcome:
        claimed: list[ClaimedRecipient] = []
        suppressed: list[RecipientId] = []
        count = self.count_claimed_between(request.day_start, request.day_end)
        for row in self.due_recipients(request.now):
            if len(claimed) >= request.limit or count >= request.day_cap:
                break
            if self.is_suppressed(row):
                self.recipients[row.id] = replace(
                    row, status=RecipientStatus.SUPPRESSED
                )
                suppressed.append(row.id)
                continue
            attempt_id = SendAttemptId(self.next_attempt_id)
            self.next_attempt_id += 1
            self.attempts[attempt_id] = row.id
            self.recipients[row.id] = replace(
                row, status=RecipientStatus.SENDING, claimed_at=request.now
            )
            claimed.append(ClaimedRecipient(row, attempt_id))
            count += 1
        return ClaimOutcome(tuple(claimed), tuple(suppressed))

    def due_recipients(self, now: datetime) -> list[Recipient]:
        due = [
            row
            for row in self.recipients.values()
            if row.status is RecipientStatus.SCHEDULED
            and row.send_at is not None
            and row.send_at <= now
            and self.campaign_is_scheduled(row.campaign_id)
        ]
        return sorted(due, key=lambda row: (row.send_at or now, row.id))

    def campaign_is_scheduled(self, campaign_id: CampaignId) -> bool:
        if self.campaigns is None:
            return True
        campaign = self.campaigns.get(campaign_id)
        return campaign is not None and campaign.status is CampaignStatus.SCHEDULED

    def is_suppressed(self, row: Recipient) -> bool:
        return self.suppressions is not None and self.suppressions.contains(row.email)

    def finish_attempt(self, result: AttemptResult) -> None:
        recipient_id = self.attempts.get(result.attempt_id)
        if recipient_id is None or result.attempt_id in self.finished_attempts:
            raise ProgrammerError("Attempt is already finished.")
        self.finished_attempts.add(result.attempt_id)
        row = self.recipients[recipient_id]
        increment = 1 if result.outcome in COUNTED_ATTEMPT_OUTCOMES else 0
        self.recipients[recipient_id] = replace(
            row,
            status=result.next_status,
            send_at=result.next_send_at,
            attempt_count=row.attempt_count + increment,
            last_error_code=result.error_code,
            provider_message_id=result.provider_message_id,
            sent_at=result.finished_at
            if result.next_status is RecipientStatus.SENT
            else None,
        )

    def mark_stale_sending_for_review(self, now: datetime) -> int:
        stale = [
            row
            for row in self.recipients.values()
            if row.status is RecipientStatus.SENDING
        ]
        for row in stale:
            self.recipients[row.id] = replace(row, status=RecipientStatus.NEEDS_REVIEW)
        return len(stale)

    def resolve_needs_review(
        self,
        recipient_id: RecipientId,
        to_status: RecipientStatus,
        now: datetime,
        send_at: datetime | None = None,
    ) -> bool:
        row = self.recipients.get(recipient_id)
        if row is None or row.status != RecipientStatus.NEEDS_REVIEW:
            return False
        self.recipients[recipient_id] = replace(
            row,
            status=to_status,
            send_at=send_at,
            sent_at=now if to_status is RecipientStatus.SENT else None,
        )
        return True
