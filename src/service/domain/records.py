import base64
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import NewType

AccountId = NewType("AccountId", int)
DocumentId = NewType("DocumentId", int)


class AccountStatus(Enum):
    PENDING_EMAIL = "pending_email"
    PENDING_REVIEW = "pending_review"
    VERIFICATION_PENDING = "verification_pending"
    HUMAN_REVIEW = "human_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    PERMANENTLY_BANNED = "permanently_banned"
    SUSPENDED = "suspended"


class RiskOutcome(Enum):
    AUTO_APPROVE = "auto_approve"
    AUTO_REJECT = "auto_reject"
    GREY_ZONE = "grey_zone"


class Impersonation(Enum):
    CLEAR = "clear"
    SUSPECT = "suspect"
    BLOCKED = "blocked"


class DocumentKind(Enum):
    GOVERNMENT_ID = "government_id"
    BUSINESS_REGISTRATION = "business_registration"
    AUTHORISATION_PROOF = "authorisation_proof"
    SAMPLE_EMAIL = "sample_email"


REQUIRED_DOCUMENT_KINDS = frozenset(
    {
        DocumentKind.GOVERNMENT_ID,
        DocumentKind.BUSINESS_REGISTRATION,
        DocumentKind.AUTHORISATION_PROOF,
    }
)


@dataclass(frozen=True)
class Account:
    id: AccountId
    name: str
    business_name: str
    business_email: str
    sending_domain: str
    intended_use: str
    status: AccountStatus
    email_verified: bool
    domain_verified: bool
    domain_proof_value: str
    account_token_hash: str = field(repr=False)
    risk_score: int | None = None
    decision_reason: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    verification_attempts: int = 0
    identity_fingerprint: str | None = field(default=None, repr=False)
    duplicate_identity: bool = False


@dataclass(frozen=True)
class NewAccount:
    name: str
    business_name: str
    business_email: str
    sending_domain: str
    intended_use: str
    domain_proof_value: str
    account_token_hash: str = field(repr=False)


@dataclass(frozen=True)
class Signals:
    email_otp_done: bool
    domain_proof_done: bool
    email_domain_matches: bool
    disposable_email: bool
    domain_age_days: int | None
    live_website: bool | None
    impersonation: Impersonation


@dataclass(frozen=True)
class RiskAssessment:
    score: int
    outcome: RiskOutcome
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class OtpChallenge:
    account_id: AccountId
    code_hash: str = field(repr=False)
    attempts: int = 0
    created_at: datetime | None = None
    expires_at: datetime | None = None
    consumed_at: datetime | None = None


@dataclass(frozen=True)
class DocumentMeta:
    id: DocumentId
    account_id: AccountId
    kind: DocumentKind
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_at: datetime


@dataclass(frozen=True)
class AuditEvent:
    id: int
    account_id: AccountId | None
    at: datetime
    actor: str
    action: str
    detail: str


@dataclass(frozen=True)
class AuditRecord:
    account_id: AccountId | None
    at: datetime
    actor: str
    action: str
    detail: str


@dataclass(frozen=True)
class LicenseRecord:
    expires_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class LicenseClaims:
    account_id: AccountId
    sending_domain: str
    issued_at: datetime
    expires_at: datetime
    token_id: str


PROOF_PREFIX = "claims-mailer-verify="


def txt_name(account: Account) -> str:
    return f"_claims-mailer.{account.sending_domain}"


def txt_value(account: Account) -> str:
    return f"{PROOF_PREFIX}{account.domain_proof_value.strip()}"


def normalize_txt_record(record: str) -> str:
    return record.strip().strip('"').strip()


def proof_matches(account: Account, records: Sequence[str]) -> bool:
    expected = normalize_txt_record(txt_value(account))
    return expected in {normalize_txt_record(record) for record in records}


def proof_mismatch_detail(account: Account, records: Sequence[str]) -> str:
    expected = normalize_txt_record(txt_value(account))
    normalized = [normalize_txt_record(record) for record in records]
    outcome = "found_but_mismatch" if normalized else "not_found"
    lens = ",".join(str(len(record)) for record in normalized) or "-"
    shas = ",".join(short_hash(record) for record in normalized) or "-"
    return (
        f"{outcome} records={len(normalized)} expected_len={len(expected)} "
        f"record_lens={lens} expected_sha={short_hash(expected)} "
        f"record_shas={shas}"
    )


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:8]


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def encode_token(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")
