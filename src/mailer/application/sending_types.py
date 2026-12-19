from dataclasses import dataclass, field
from datetime import timedelta

from mailer.domain.guard import GuardConfig
from mailer.domain.ports import (
    AppStateRepository,
    AuditRepository,
    CampaignRepository,
    Clock,
    LicenseProvider,
    MailGateway,
    RecipientRepository,
    Rng,
    SuppressionRepository,
    Transactions,
    UserConfigProvider,
)
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.states import RecipientStatus

DEFAULT_TICK_LIMIT = 5
RETRY_JITTER_SECONDS = 120
CAMPAIGN_SCAN_LIMIT = 1000
WINDOW_SEARCH_DAYS = 60
HOURLY_WINDOW = timedelta(hours=1)
CLAIM_COUNT_END_NUDGE = timedelta(seconds=1)

IDLE_PAUSED = "paused"
IDLE_PAUSED_BY_GUARD = "paused_by_guard"
IDLE_LICENSE_SUSPENDED = "license_suspended"
IDLE_LICENSE_DOMAIN_MISMATCH = "license_domain_mismatch"
IDLE_HOURLY_CAP = "hourly_cap"
IDLE_DAILY_CAP = "daily_cap"
IDLE_NOT_CONFIGURED = "not_configured"

ACTIVE_STATUSES = (
    RecipientStatus.PENDING,
    RecipientStatus.SCHEDULED,
    RecipientStatus.SENDING,
    RecipientStatus.NEEDS_REVIEW,
)


@dataclass(frozen=True)
class SendingStores:
    transactions: Transactions
    campaigns: CampaignRepository
    recipients: RecipientRepository
    suppressions: SuppressionRepository
    audit: AuditRepository


@dataclass(frozen=True)
class SendingRuntime:
    app_state: AppStateRepository
    license_provider: LicenseProvider
    gateway: MailGateway
    clock: Clock
    rng: Rng


@dataclass(frozen=True)
class SendingMessageConfig:
    unsubscribe_secret: bytes
    public_base_url: str


@dataclass(frozen=True)
class SendingPacingConfig:
    scheduler_config: SchedulerConfig
    retry_attempts: int
    retry_backoff_minutes: tuple[int, ...]
    lateness_grace_minutes: int
    tick_limit: int
    guard: GuardConfig = field(default_factory=GuardConfig)


@dataclass(frozen=True)
class SendingAdapters:
    clock: Clock | None = None
    rng: Rng | None = None
    gate: LicenseProvider | None = None


@dataclass(frozen=True)
class SendingDeps:
    stores: SendingStores
    runtime: SendingRuntime
    message: SendingMessageConfig
    pacing: SendingPacingConfig
    user_config: UserConfigProvider


@dataclass(frozen=True)
class TickReport:
    claimed: int = 0
    sent: int = 0
    retried: int = 0
    failed: int = 0
    suppressed: int = 0
    replanned: int = 0
    released: int = 0
    idle_reason: str | None = None


@dataclass
class TickCounts:
    sent: int = 0
    retried: int = 0
    failed: int = 0
    released: int = 0
    configuration_code: str | None = None
    stopped_reason: str | None = None
