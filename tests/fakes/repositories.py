from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import date, datetime

from mailer.domain.ports import LicenseStatus
from mailer.domain.records import (
    AppState,
    AttemptResult,
    AuditEntry,
    Campaign,
    CampaignStatus,
    ClaimOutcome,
    ClaimRequest,
    NewCampaign,
    NewRecipient,
    Recipient,
    Suppression,
    SuppressionReason,
    TemplateRecord,
    TransitionRequest,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    RecipientId,
    SnsMessageId,
)


class FakeTransactions:
    def transaction(self) -> AbstractContextManager[None]:
        return nullcontext()


class FakeCampaignRepository:
    def __init__(self) -> None:
        self.campaigns: dict[CampaignId, Campaign] = {}
        self.next_id = 1

    def create(self, campaign: NewCampaign) -> CampaignId:
        campaign_id = CampaignId(self.next_id)
        self.next_id += 1
        self.campaigns[campaign_id] = Campaign(
            campaign_id,
            campaign.created_at,
            campaign.name,
            campaign.source_filename,
            campaign.subject,
            campaign.body,
            CampaignStatus.DRAFT,
            0,
        )
        return campaign_id

    def get(self, campaign_id: CampaignId) -> Campaign | None:
        return self.campaigns.get(campaign_id)

    def set_status(self, campaign_id: CampaignId, status: CampaignStatus) -> None:
        campaign = self.campaigns[campaign_id]
        self.campaigns[campaign_id] = Campaign(
            campaign.id,
            campaign.created_at,
            campaign.name,
            campaign.source_filename,
            campaign.subject_snapshot,
            campaign.body_snapshot,
            status,
            campaign.total,
        )

    def list_recent(self, limit: int) -> tuple[Campaign, ...]:
        return tuple(
            sorted(self.campaigns.values(), key=lambda row: row.created_at)[-limit:]
        )


class FakeRecipientRepository:
    def __init__(self) -> None:
        self.recipients: dict[RecipientId, Recipient] = {}
        self.next_id = 1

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
            self.recipients[recipient_id] = Recipient(
                row.id,
                row.campaign_id,
                row.email,
                row.first_name,
                row.last_name,
                row.company,
                row.list_type,
                RecipientStatus.SCHEDULED,
                send_at,
                row.claimed_at,
                row.attempt_count,
                row.last_error_code,
                row.provider_message_id,
                row.sent_at,
            )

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
        return ClaimOutcome((), ())

    def finish_attempt(self, result: AttemptResult) -> None:
        return None

    def mark_stale_sending_for_review(self, now: datetime) -> int:
        return 0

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
        self.recipients[recipient_id] = Recipient(
            row.id,
            row.campaign_id,
            row.email,
            row.first_name,
            row.last_name,
            row.company,
            row.list_type,
            to_status,
            send_at,
            row.claimed_at,
            row.attempt_count,
            row.last_error_code,
            row.provider_message_id,
            row.sent_at,
        )
        return True


class FakeSuppressionRepository:
    def __init__(self) -> None:
        self.suppressions: dict[EmailAddress, Suppression] = {}

    def add(
        self,
        email: EmailAddress,
        reason: SuppressionReason,
        created_at: datetime,
        source_campaign_id: CampaignId | None,
    ) -> bool:
        if email in self.suppressions:
            return False
        self.suppressions[email] = Suppression(
            email, reason, created_at, source_campaign_id
        )
        return True

    def contains(self, email: EmailAddress) -> bool:
        return email in self.suppressions

    def filter_suppressed(
        self, emails: Sequence[EmailAddress]
    ) -> frozenset[EmailAddress]:
        return frozenset(email for email in emails if email in self.suppressions)

    def search(self, query: str, limit: int, offset: int) -> tuple[Suppression, ...]:
        matches = (
            row for row in self.suppressions.values() if query in row.email.value
        )
        return tuple(matches)[offset : offset + limit]

    def count(self) -> int:
        return len(self.suppressions)


class FakeTemplateRepository:
    def __init__(self) -> None:
        self.template: TemplateRecord | None = None

    def get(self) -> TemplateRecord | None:
        return self.template

    def save(self, subject: str, body_text: str, now: datetime) -> None:
        self.template = TemplateRecord(subject, body_text, now)


class FakeAppStateRepository:
    def __init__(self) -> None:
        self.state = AppState(False, False, LicenseStatus.ACTIVE, None, None, None)

    def get(self) -> AppState:
        return self.state

    def set_paused(self, paused: bool) -> None:
        self.state = AppState(
            paused,
            self.state.paused_by_guard,
            self.state.license_status,
            self.state.license_changed_at,
            self.state.license_reason,
            self.state.first_send_day,
        )

    def set_paused_by_guard(self, paused: bool) -> None:
        self.state = AppState(
            self.state.paused,
            paused,
            self.state.license_status,
            self.state.license_changed_at,
            self.state.license_reason,
            self.state.first_send_day,
        )

    def set_license(
        self, status: LicenseStatus, reason: str | None, now: datetime
    ) -> None:
        self.state = AppState(
            self.state.paused,
            self.state.paused_by_guard,
            status,
            now,
            reason,
            self.state.first_send_day,
        )

    def set_first_send_day(self, day: date) -> bool:
        if self.state.first_send_day is not None:
            return False
        self.state = AppState(
            self.state.paused,
            self.state.paused_by_guard,
            self.state.license_status,
            self.state.license_changed_at,
            self.state.license_reason,
            day,
        )
        return True


class FakeAuditRepository:
    def __init__(self) -> None:
        self.entries: list[tuple[datetime, str, str, Mapping[str, str]]] = []

    def append(
        self, at: datetime, actor: str, action: str, detail: Mapping[str, str]
    ) -> None:
        self.entries.append((at, actor, action, detail))

    def recent(self, limit: int) -> tuple[AuditEntry, ...]:
        recent_entries = self.entries[-limit:]
        return tuple(
            AuditEntry(index, at, actor, action, detail)
            for index, (at, actor, action, detail) in enumerate(recent_entries, 1)
        )


class FakeProviderEventRepository:
    def __init__(self) -> None:
        self.events: set[SnsMessageId] = set()

    def record(
        self, sns_message_id: SnsMessageId, received_at: datetime, kind: str
    ) -> bool:
        if sns_message_id in self.events:
            return False
        self.events.add(sns_message_id)
        return True

    def mark_processed(self, sns_message_id: SnsMessageId, now: datetime) -> None:
        return None
