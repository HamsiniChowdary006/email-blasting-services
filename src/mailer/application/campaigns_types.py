from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Mapping

from mailer.application.sending_types import SendingDeps
from mailer.domain.import_types import ImportLimits, ImportReport
from mailer.domain.ports import (
    AppStateRepository,
    AuditRepository,
    CampaignRepository,
    Clock,
    CsvExporter,
    ImportSkipRepository,
    RecipientFileReaders,
    RecipientRepository,
    Rng,
    SuppressionRepository,
    TemplateRepository,
    Transactions,
    UserConfigProvider,
)
from mailer.domain.records import Campaign, Recipient
from mailer.domain.rendering import RenderedMessage, RenderErrorKind
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.screening import ScreeningViolation
from mailer.domain.states import RecipientStatus

CAMPAIGN_SCAN_LIMIT = 1000
SUPPRESSION_PAGE_CHUNK = 500
LOAD_HORIZON_DAYS = 61


@dataclass(frozen=True)
class CampaignDeps:
    campaigns: CampaignRepository
    recipients: RecipientRepository
    suppressions: SuppressionRepository
    template: TemplateRepository
    app_state: AppStateRepository
    audit: AuditRepository
    skips: ImportSkipRepository
    transactions: Transactions
    clock: Clock
    rng: Rng
    scheduler_config: SchedulerConfig
    user_config: UserConfigProvider
    unsubscribe_secret: bytes = field(repr=False)
    public_base_url: str
    sending_deps: SendingDeps
    exporter: CsvExporter
    limits: ImportLimits
    readers: RecipientFileReaders


@dataclass(frozen=True)
class TemplateFailure:
    kind: RenderErrorKind | None = None
    placeholder: str = ""
    suggestion: str | None = None
    screening: tuple[ScreeningViolation, ...] = ()


class CampaignFailureKind(Enum):
    NOT_FOUND = "not_found"
    NOT_DRAFT = "not_draft"
    NO_RECIPIENTS = "no_recipients"
    UNPLACED = "unplaced"
    NOT_CANCELLABLE = "not_cancellable"
    NOT_NEEDS_REVIEW = "not_needs_review"
    CAMPAIGN_CANCELLED = "campaign_cancelled"
    RENDER_FAILED = "render_failed"
    IMPERSONATION_BLOCKED = "impersonation_blocked"
    NOT_CONFIGURED = "not_configured"
    NOT_APPROVED = "not_approved"
    SANDBOX_BLOCKED = "sandbox_blocked"


@dataclass(frozen=True)
class CampaignFailure:
    kind: CampaignFailureKind
    count: int = 0
    detail: str = ""
    screening: tuple[ScreeningViolation, ...] = ()


@dataclass(frozen=True)
class UploadOutcome:
    campaign: Campaign
    report: ImportReport


@dataclass(frozen=True)
class DayPlan:
    day: date
    count: int
    first_at: datetime
    last_at: datetime


@dataclass(frozen=True)
class Review:
    campaign: Campaign
    preview: RenderedMessage
    recipient_count: int
    days: tuple[DayPlan, ...]
    unplaced: int
    sandbox_test_mode: bool = False
    sandbox_block_reason: str = ""


@dataclass(frozen=True)
class DashboardData:
    campaign: Campaign | None
    draft: Campaign | None
    counts: Mapping[RecipientStatus, int]
    today_planned: int
    today_claimed: int
    today_progress_percent: int
    next_send_at: datetime | None
    today_times: tuple[datetime, ...]
    needs_review: tuple[Recipient, ...]
    failed: tuple[Recipient, ...]
    recent: tuple[Recipient, ...]
    paused: bool
    paused_by_guard: bool
    license_suspended: bool
    configuration_paused: bool
