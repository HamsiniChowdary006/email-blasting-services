from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Mapping

from mailer.domain.states import RecipientStatus
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    OtpChallengeId,
    ProviderMessageId,
    RecipientId,
    SendAttemptId,
    SessionIdHash,
    UserId,
)


class ListType(str, Enum):
    COLD = "cold"
    OPT_IN = "opt_in"


class CampaignStatus(str, Enum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class SuppressionReason(str, Enum):
    UNSUBSCRIBED = "unsubscribed"
    HARD_BOUNCE = "hard_bounce"
    COMPLAINT = "complaint"
    MANUAL = "manual"


class AttemptOutcome(str, Enum):
    SENT = "sent"
    TRANSIENT_ERROR = "transient_error"
    PERMANENT_ERROR = "permanent_error"
    CONFIGURATION_ERROR = "configuration_error"


class LicenseStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class UserRole(str, Enum):
    CLIENT = "client"
    DEVELOPER = "developer"


@dataclass(frozen=True)
class Campaign:
    id: CampaignId
    created_at: datetime
    name: str
    source_filename: str
    subject_snapshot: str
    body_snapshot: str
    status: CampaignStatus
    total: int


@dataclass(frozen=True)
class NewCampaign:
    name: str
    source_filename: str
    subject: str
    body: str
    created_at: datetime


@dataclass(frozen=True)
class NewRecipient:
    email: EmailAddress
    list_type: ListType
    first_name: str = ""
    last_name: str = ""
    company: str = ""


@dataclass(frozen=True)
class Recipient:
    id: RecipientId
    campaign_id: CampaignId
    email: EmailAddress
    first_name: str
    last_name: str
    company: str
    list_type: ListType
    status: RecipientStatus
    send_at: datetime | None
    claimed_at: datetime | None
    attempt_count: int
    last_error_code: str | None
    provider_message_id: ProviderMessageId | None
    sent_at: datetime | None


@dataclass(frozen=True)
class ClaimRequest:
    now: datetime
    limit: int
    day_start: datetime
    day_end: datetime
    day_cap: int


@dataclass(frozen=True)
class ClaimedRecipient:
    recipient: Recipient
    attempt_id: SendAttemptId


@dataclass(frozen=True)
class ClaimOutcome:
    claimed: tuple[ClaimedRecipient, ...]
    suppressed: tuple[RecipientId, ...]


@dataclass(frozen=True)
class TransitionRequest:
    recipient_id: RecipientId
    expected_from: RecipientStatus
    to: RecipientStatus
    now: datetime
    send_at: datetime | None = None


@dataclass(frozen=True)
class AttemptResult:
    attempt_id: SendAttemptId
    outcome: AttemptOutcome
    finished_at: datetime
    next_status: RecipientStatus
    error_code: str | None = None
    provider_message_id: ProviderMessageId | None = None
    next_send_at: datetime | None = None


@dataclass(frozen=True)
class Suppression:
    email: EmailAddress
    reason: SuppressionReason
    created_at: datetime
    source_campaign_id: CampaignId | None


@dataclass(frozen=True)
class TemplateRecord:
    subject: str
    body_text: str
    updated_at: datetime


@dataclass(frozen=True)
class AppState:
    paused: bool
    paused_by_guard: bool
    license_status: LicenseStatus
    license_changed_at: datetime | None
    license_reason: str | None
    first_send_day: date | None


@dataclass(frozen=True)
class User:
    id: UserId
    email: EmailAddress
    role: UserRole
    password_hash: str | None
    totp_secret: str | None
    created_at: datetime
    locked_until: datetime | None


@dataclass(frozen=True)
class OtpChallenge:
    id: OtpChallengeId
    user_id: UserId
    code_hash: str
    created_at: datetime
    expires_at: datetime
    attempts: int
    consumed_at: datetime | None
    last_attempt_at: datetime | None


@dataclass(frozen=True)
class SessionRecord:
    id_hash: SessionIdHash
    user_id: UserId
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class CampaignExportRow:
    campaign: Campaign
    counts: Mapping[RecipientStatus, int]


@dataclass(frozen=True)
class AuditEntry:
    id: int
    at: datetime
    actor: str
    action: str
    detail: Mapping[str, str]
