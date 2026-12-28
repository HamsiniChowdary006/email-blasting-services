from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from urllib.parse import urlsplit

from mailer.domain.user_config import SecretName

ACCOUNT_PROFILE_SECRET_NAME = SecretName("account_profile")
ACCOUNT_PROFILE_B_SECRET_NAME = SecretName("account_profile_b")
ACCOUNT_TOKEN_SECRET_NAME = SecretName("account_token")
ACCOUNT_PROOF_SECRET_NAME = SecretName("account_proof")
LICENSE_TOKEN_SECRET_NAME = SecretName("license_token")
LICENSE_PUBLIC_KEY_SECRET_NAME = SecretName("license_public_key")
ACCOUNT_BLOCKED_SECRET_NAME = SecretName("account_blocked_reason")
ACCOUNT_PENDING_SECRET_NAME = SecretName("account_pending")
ACCOUNT_DETAIL_SECRET_NAME = SecretName("account_last_detail")
ALL_ACCOUNT_SECRET_NAMES = (
    ACCOUNT_PROFILE_SECRET_NAME,
    ACCOUNT_PROFILE_B_SECRET_NAME,
    ACCOUNT_TOKEN_SECRET_NAME,
    ACCOUNT_PROOF_SECRET_NAME,
    LICENSE_TOKEN_SECRET_NAME,
    LICENSE_PUBLIC_KEY_SECRET_NAME,
    ACCOUNT_BLOCKED_SECRET_NAME,
    ACCOUNT_PENDING_SECRET_NAME,
    ACCOUNT_DETAIL_SECRET_NAME,
)
MAX_LICENSE_LIFETIME = timedelta(hours=48)

REQUIRED_DOCUMENTS: tuple[tuple[str, str], ...] = (
    ("government_id", "Government ID for the account owner"),
    ("business_registration", "Business registration document"),
    (
        "authorisation_proof",
        "Proof you are authorised to act for this business and domain",
    ),
)


class AccountStatus(str, Enum):
    PENDING_EMAIL = "pending_email"
    PENDING_REVIEW = "pending_review"
    VERIFICATION_PENDING = "verification_pending"
    HUMAN_REVIEW = "human_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    PERMANENTLY_BANNED = "permanently_banned"
    SUSPENDED = "suspended"


REJECTED_STATUSES = frozenset(
    {AccountStatus.REJECTED, AccountStatus.PERMANENTLY_BANNED}
)
WAITING_STATUSES = frozenset(
    {
        AccountStatus.PENDING_REVIEW,
        AccountStatus.VERIFICATION_PENDING,
        AccountStatus.HUMAN_REVIEW,
    }
)


class AccountServiceErrorKind(str, Enum):
    UNREACHABLE = "unreachable"
    VALIDATION = "validation"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    RATE_LIMITED = "rate_limited"
    INVALID_CODE = "invalid_code"
    EXPIRED_CODE = "expired_code"
    DELIVERY_FAILED = "delivery_failed"
    BAD_RESPONSE = "bad_response"


class GateKind(str, Enum):
    DISABLED = "disabled"
    NOT_SIGNED_IN = "not_signed_in"
    PENDING_EMAIL = "pending_email"
    PENDING_REVIEW = "pending_review"
    REJECTED = "rejected"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    EXPIRED = "expired"
    INVALID = "invalid"
    NO_LICENSE = "no_license"
    ACTIVE = "active"


@dataclass(frozen=True)
class AccountProfile:
    account_id: int
    name: str
    business_name: str
    business_email: str
    sending_domain: str
    status: AccountStatus
    email_verified: bool
    domain_verified: bool
    decision_reason: str = ""


@dataclass(frozen=True)
class DomainProof:
    txt_name: str
    txt_value: str


@dataclass(frozen=True)
class AccountGrant:
    profile: AccountProfile
    account_token: str = field(repr=False)
    proof: DomainProof | None = None


@dataclass(frozen=True)
class SignupDetails:
    name: str
    business_name: str
    business_email: str
    sending_domain: str
    intended_use: str


@dataclass(frozen=True)
class LicenseGrant:
    token: str = field(repr=False)
    expires_at: datetime | None = None


@dataclass(frozen=True)
class LicenseClaims:
    account_id: int
    sending_domain: str
    issued_at: datetime
    expires_at: datetime
    token_id: str


@dataclass(frozen=True)
class DocumentUpload:
    kind: str
    filename: str
    content_type: str
    content: bytes = field(repr=False)


@dataclass(frozen=True)
class AccountServiceError:
    kind: AccountServiceErrorKind
    code: str
    message: str


class VerificationOutcome(str, Enum):
    VERIFIED = "verified"
    IN_PROGRESS = "verification_in_progress"
    EMAIL_REQUIRED = "email_verification_required"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


@dataclass(frozen=True)
class VerificationProgress:
    outcome: VerificationOutcome
    identity_check_available: bool = False
    documents_required: bool = False


@dataclass(frozen=True)
class IdentityCheckLaunch:
    start_url: str = field(repr=False)


def trusted_identity_start_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and trusted_identity_host(parsed.hostname or "")
        and not parsed.username
        and not parsed.password
        and port in (None, 443)
        and parsed.path not in ("", "/")
    )


def trusted_identity_host(hostname: str) -> bool:
    return hostname == "didit.me" or hostname.endswith(".didit.me")


@dataclass(frozen=True)
class GateState:
    kind: GateKind
    profile: AccountProfile | None = None
    expires_at: datetime | None = None
    detail: str = ""

    @property
    def can_send(self) -> bool:
        return self.kind is GateKind.ACTIVE


LICENSE_CLOCK_SKEW = timedelta(minutes=5)


def license_claims_problem(claims: LicenseClaims, now: datetime) -> str:
    lifetime = claims.expires_at - claims.issued_at
    if lifetime <= timedelta(0) or lifetime > MAX_LICENSE_LIFETIME:
        return "license_lifetime_out_of_range"
    if now >= claims.expires_at:
        return "license_expired"
    if now + LICENSE_CLOCK_SKEW < claims.issued_at:
        return "license_not_yet_valid"
    return ""


def domain_matches_license(domain: str, licensed_domain: str) -> bool:
    normalized = domain.strip().lower()
    licensed = licensed_domain.strip().lower()
    return normalized == licensed or normalized.endswith("." + licensed)


def not_signed_in_error() -> AccountServiceError:
    return AccountServiceError(
        AccountServiceErrorKind.UNAUTHORIZED,
        "not_signed_in",
        "Sign in to your account first.",
    )


def account_id_required_error(message: str) -> AccountServiceError:
    return AccountServiceError(
        AccountServiceErrorKind.VALIDATION, "account_id_required", message
    )
