from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence

from mailer.domain.errors import Result, SendError
from mailer.domain.ports import Clock as Clock
from mailer.domain.ports import RateLimiter as RateLimiter
from mailer.domain.ports import SecretSource as SecretSource
from service.domain.activation import ActivationNotice, ChecklistEntry
from service.domain.identity import (
    IdentityAttempt,
    IdentityCheckRequest,
    IdentityOutcome,
    IdentityProviderError,
    IdentitySession,
    StartedIdentitySession,
)
from service.domain.records import (
    Account,
    AccountId,
    AccountStatus,
    AuditEvent,
    AuditRecord,
    DocumentId,
    DocumentKind,
    DocumentMeta,
    LicenseRecord,
    NewAccount,
    OtpChallenge,
)


class AccountRepository(Protocol):
    def create(self, account: NewAccount, now: datetime) -> AccountId: ...

    def get(self, account_id: AccountId) -> Account | None: ...

    def get_by_email(self, email: str) -> Account | None: ...

    def verified_domain_owner(self, domain: str) -> Account | None: ...

    def set_status(
        self, account_id: AccountId, status: AccountStatus, reason: str, now: datetime
    ) -> None: ...

    def set_email_verified(self, account_id: AccountId, now: datetime) -> None: ...

    def set_domain_verified(self, account_id: AccountId, now: datetime) -> None: ...

    def set_risk(
        self, account_id: AccountId, score: int, reason: str, now: datetime
    ) -> None: ...

    def set_account_token_hash(
        self, account_id: AccountId, token_hash: str, now: datetime
    ) -> None: ...

    def list_by_status(self, status: AccountStatus) -> tuple[Account, ...]: ...

    def list_all(self) -> tuple[Account, ...]: ...

    def increment_verification_attempts(
        self, account_id: AccountId, now: datetime
    ) -> int: ...

    def set_identity_markers(
        self,
        account_id: AccountId,
        fingerprint: str | None,
        duplicate: bool,
        now: datetime,
    ) -> None: ...

    def account_with_fingerprint(self, fingerprint: str) -> Account | None: ...


class OtpRepository(Protocol):
    def create(self, challenge: OtpChallenge) -> None: ...

    def latest(self, account_id: AccountId) -> OtpChallenge | None: ...

    def record_attempt(self, account_id: AccountId, attempts: int) -> None: ...

    def consume(self, account_id: AccountId, at: datetime) -> None: ...


class DocumentStore(Protocol):
    def put(self, account_id: AccountId, kind: DocumentKind, content: bytes) -> str: ...

    def get(self, storage_key: str) -> bytes | None: ...


class DocumentRepository(Protocol):
    def add(self, meta: DocumentMeta, storage_key: str) -> DocumentId: ...

    def list_for_account(self, account_id: AccountId) -> tuple[DocumentMeta, ...]: ...

    def storage_key(self, document_id: DocumentId) -> str | None: ...

    def delete_for_account(self, account_id: AccountId) -> int: ...


class AuditRepository(Protocol):
    def append(self, record: AuditRecord) -> None: ...

    def list_for_account(self, account_id: AccountId) -> tuple[AuditEvent, ...]: ...

    def list_recent(self, limit: int) -> tuple[AuditEvent, ...]: ...


class LicenseRepository(Protocol):
    def record_issued(
        self, token_id: str, account_id: AccountId, expires_at: datetime
    ) -> None: ...

    def revoke(self, token_id: str, at: datetime) -> None: ...

    def revoke_all_for_account(self, account_id: AccountId, at: datetime) -> None: ...

    def is_revoked(self, token_id: str) -> bool: ...

    def latest_for_account(self, account_id: AccountId) -> LicenseRecord | None: ...


class OtpMailer(Protocol):
    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]: ...

    def dev_code(self, code: str) -> str | None: ...


@dataclass(frozen=True)
class TxtLookup:
    records: Sequence[str] = ()
    lookup_failed: bool = False
    detail: str = ""


class DnsResolver(Protocol):
    def txt_lookup(self, name: str) -> TxtLookup: ...


class DomainIntel(Protocol):
    def domain_age_days(self, domain: str, now: datetime) -> int | None: ...

    def live_website(self, domain: str) -> bool | None: ...


class IdentityProvider(Protocol):
    def start_session(
        self, request: IdentityCheckRequest
    ) -> Result[StartedIdentitySession, IdentityProviderError]: ...

    def fetch_outcome(
        self, provider_session_id: str, expected_name: str = ""
    ) -> Result[IdentityOutcome | None, IdentityProviderError]: ...


class IdentitySessionRepository(Protocol):
    def get_for_account(self, account_id: AccountId) -> IdentitySession | None: ...

    def get_by_provider_session_id(
        self, provider_session_id: str
    ) -> IdentitySession | None: ...

    def save(self, session: IdentitySession) -> None: ...

    def record_attempt(self, session: IdentitySession) -> None: ...

    def list_attempts(self, account_id: AccountId) -> tuple[IdentityAttempt, ...]: ...

    def claim_webhook_event(self, event_id: str, at: datetime) -> bool: ...


class ActivationRepository(Protocol):
    def checklist_entries(
        self, account_id: AccountId
    ) -> tuple[ChecklistEntry, ...]: ...

    def save_checklist_entry(self, entry: ChecklistEntry) -> None: ...

    def notice_for(self, account_id: AccountId) -> ActivationNotice | None: ...

    def save_notice(self, notice: ActivationNotice) -> None: ...
