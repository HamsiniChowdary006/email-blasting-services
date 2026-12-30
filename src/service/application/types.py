from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from service.domain.activation import (
    ActivationNotice,
    ActivationStatus,
    VerificationChecklist,
)
from service.domain.identity import IdentityAttempt, IdentitySession
from service.domain.ports import (
    AccountRepository,
    ActivationRepository,
    AuditRepository,
    Clock,
    DnsResolver,
    DocumentRepository,
    DocumentStore,
    DomainIntel,
    IdentityProvider,
    IdentitySessionRepository,
    LicenseRepository,
    OtpMailer,
    OtpRepository,
    RateLimiter,
    SecretSource,
)
from service.domain.records import Account, DocumentMeta, RiskAssessment


@dataclass(frozen=True)
class ServiceConfig:
    app_secret: bytes = field(repr=False)
    admin_token_hash: str = field(repr=False)
    product_name: str = "Claims Mailer"
    otp_provider: str = "fake"
    cookie_secure: bool = True
    otp_digits: int = 6
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 5
    signup_ip_limit: int = 10
    signup_window_seconds: int = 3600
    otp_verify_ip_limit: int = 30
    otp_verify_window_seconds: int = 900
    license_account_limit: int = 60
    license_window_seconds: int = 3600
    max_document_bytes: int = 10 * 1024 * 1024
    max_documents_per_kind: int = 3
    max_document_total_bytes: int = 30 * 1024 * 1024
    otp_account_cooldown_seconds: int = 60
    otp_account_hourly_limit: int = 5
    domain_verify_limit: int = 10
    evaluate_limit: int = 10
    verification_window_seconds: int = 3600
    identity_check_enabled: bool = False
    didit_api_key: str = field(default="", repr=False)
    didit_workflow_id: str = ""
    didit_webhook_secret: str = field(default="", repr=False)
    didit_callback_url: str = ""
    identity_document_retention_days: int = 30


@dataclass(frozen=True)
class ServiceDeps:
    accounts: AccountRepository
    otps: OtpRepository
    documents: DocumentRepository
    document_store: DocumentStore
    audit: AuditRepository
    licenses: LicenseRepository
    mailer: OtpMailer
    dns: DnsResolver
    intel: DomainIntel
    clock: Clock
    secrets: SecretSource
    rate_limiter: RateLimiter
    config: ServiceConfig
    identity_sessions: IdentitySessionRepository
    activation: ActivationRepository
    identity_provider: IdentityProvider | None = None


class FailureKind(Enum):
    VALIDATION = "validation"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    RATE_LIMITED = "rate_limited"
    INVALID_CODE = "invalid_code"
    EXPIRED_CODE = "expired_code"
    DELIVERY_FAILED = "delivery_failed"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    code: str
    message: str


@dataclass(frozen=True)
class SignupRequest:
    name: str
    business_name: str
    business_email: str
    sending_domain: str
    intended_use: str
    ip: str


@dataclass(frozen=True)
class SignupGrant:
    account: Account
    account_token: str = field(repr=False)
    txt_name: str = ""
    txt_value: str = ""
    dev_code: str | None = None


@dataclass(frozen=True)
class Evaluation:
    account: Account
    assessment: RiskAssessment


@dataclass(frozen=True)
class LicenseGrant:
    token: str = field(repr=False)
    expires_at: datetime | None = None
    account: Account | None = None


@dataclass(frozen=True)
class ActivationState:
    status: ActivationStatus
    checklist: VerificationChecklist
    notice: ActivationNotice | None
    submission_complete: bool


@dataclass(frozen=True)
class ReviewQueueItem:
    account: Account
    documents: tuple[DocumentMeta, ...]
    identity: IdentitySession
    attempts: tuple[IdentityAttempt, ...] = ()
    activation: ActivationState | None = None


@dataclass(frozen=True)
class AdminAccountRow:
    account: Account
    licence_label: str
    missing_kinds: tuple[str, ...]
    activation: ActivationState | None = None


@dataclass(frozen=True)
class AdminOverview:
    rows: tuple[AdminAccountRow, ...]
    review_count: int
    approved_count: int
    suspended_count: int
