from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import date, datetime

from mailer.domain.import_types import SkippedRow
from mailer.domain.ports import LicenseStatus
from mailer.domain.records import (
    AppState,
    AttemptOutcome,
    AuditEntry,
    Campaign,
    CampaignStatus,
    NewCampaign,
    Suppression,
    SuppressionReason,
    TemplateRecord,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    SnsMessageId,
)
from tests.fakes.recipient_repository import (
    FakeRecipientRepository as FakeRecipientRepository,
)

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
        ordered = sorted(
            self.campaigns.values(),
            key=lambda row: (row.created_at, int(row.id)),
            reverse=True,
        )
        return tuple(ordered[:limit])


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
        matches = sorted(
            (row for row in self.suppressions.values() if query in row.email.value),
            key=lambda row: row.email.value,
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
        self.entries: list[AuditEntry] = []
        self.next_id = 1

    def append(
        self, at: datetime, actor: str, action: str, detail: Mapping[str, str]
    ) -> None:
        self.entries.append(AuditEntry(self.next_id, at, actor, action, dict(detail)))
        self.next_id += 1

    def recent(self, limit: int) -> tuple[AuditEntry, ...]:
        if limit <= 0:
            return ()
        return tuple(reversed(self.entries[-limit:]))


class FakeImportSkipRepository:
    def __init__(self) -> None:
        self.skips: dict[CampaignId, list[SkippedRow]] = {}

    def add_many(self, campaign_id: CampaignId, rows: Sequence[SkippedRow]) -> None:
        self.skips.setdefault(campaign_id, []).extend(rows)

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[SkippedRow, ...]:
        rows = self.skips.get(campaign_id, [])
        return tuple(sorted(rows, key=lambda row: row.row_number))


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
