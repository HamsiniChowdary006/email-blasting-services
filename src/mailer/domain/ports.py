from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping, Protocol, Sequence, TypeAlias, TypeVar

from mailer.domain import records
from mailer.domain.account_ports import AccountService as AccountService
from mailer.domain.account_ports import LicenseProvider as LicenseProvider
from mailer.domain.account_ports import LicenseTokenVerifier as LicenseTokenVerifier
from mailer.domain.errors import Result, SendError
from mailer.domain.import_types import (
    ImportFailure,
    ImportLimits,
    RawTable,
    SkippedRow,
)
from mailer.domain.records import (
    AppState,
    AttemptResult,
    AuditEntry,
    Campaign,
    CampaignExportRow,
    CampaignStatus,
    ClaimOutcome,
    ClaimRequest,
    NewCampaign,
    NewRecipient,
    OtpChallenge,
    Recipient,
    SessionRecord,
    Suppression,
    SuppressionReason,
    TemplateRecord,
    TransitionRequest,
    User,
    UserRole,
)
from mailer.domain.rendering import RenderedMessage as RenderedMessage
from mailer.domain.ses_setup import (
    SesAccountSnapshot,
    SesIdentitySnapshot,
    SesWizardState,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.transactional import TransactionalMessage as TransactionalMessage
from mailer.domain.user_config import (
    SecretName,
    SecretValue,
    SesCredentials,
    UserConfig,
)
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    OtpChallengeId,
    ProviderMessageId,
    RecipientId,
    SessionIdHash,
    SnsMessageId,
    UserId,
)

Item = TypeVar("Item")
LicenseStatus = records.LicenseStatus
OutgoingMessage: TypeAlias = RenderedMessage | TransactionalMessage


class Clock(Protocol):
    def now(self) -> datetime: ...


class Rng(Protocol):
    def randint(self, low: int, high: int) -> int: ...

    def uniform(self, low: float, high: float) -> float: ...

    def shuffled(self, items: Sequence[Item]) -> list[Item]: ...


class SecretSource(Protocol):
    def token_bytes(self, length: int) -> bytes: ...

    def numeric_code(self, digits: int) -> str: ...


class MailGateway(Protocol):
    def send(
        self, message: OutgoingMessage
    ) -> Result[ProviderMessageId, SendError]: ...


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password: str, stored_hash: str) -> bool: ...


class CsvExporter(Protocol):
    def contacts_csv(self, rows: Sequence[NewRecipient]) -> str: ...

    def campaigns_csv(self, rows: Sequence[CampaignExportRow]) -> str: ...

    def suppression_csv(self, rows: Sequence[Suppression]) -> str: ...

    def skipped_csv(self, rows: Sequence[SkippedRow]) -> str: ...

    def example_csv(self) -> str: ...


@dataclass(frozen=True)
class IdentityCheck:
    identity: str
    verified_for_sending: bool
    dkim_status: str
    raw_status: str
    is_fake: bool = False


@dataclass(frozen=True)
class AccountCheck:
    production_access: bool
    sending_enabled: bool
    enforcement_status: str
    is_fake: bool = False


class IdentityChecker(Protocol):
    def identity_status(
        self, address: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]: ...

    def account_status(self) -> Result[AccountCheck, SendError]: ...


class RateLimiter(Protocol):
    def allow(self, key: str, limit: int, window_seconds: int) -> bool: ...


class RecipientFileReader(Protocol):
    def read(
        self, data: bytes, limits: ImportLimits
    ) -> Result[RawTable, ImportFailure]: ...


@dataclass(frozen=True)
class RecipientFileReaders:
    csv: RecipientFileReader
    xlsx: RecipientFileReader


class Transactions(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...


class CampaignRepository(Protocol):
    def create(self, campaign: NewCampaign) -> CampaignId: ...

    def get(self, campaign_id: CampaignId) -> Campaign | None: ...

    def set_status(self, campaign_id: CampaignId, status: CampaignStatus) -> None: ...

    def list_recent(self, limit: int) -> tuple[Campaign, ...]: ...


class RecipientRepository(Protocol):
    def add_many(
        self, campaign_id: CampaignId, rows: Sequence[NewRecipient]
    ) -> None: ...

    def get(self, recipient_id: RecipientId) -> Recipient | None: ...

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[Recipient, ...]: ...

    def count_by_status(
        self, campaign_id: CampaignId
    ) -> Mapping[RecipientStatus, int]: ...

    def planned_send_times(
        self, start: datetime, end: datetime
    ) -> tuple[datetime, ...]: ...

    def schedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None: ...

    def reschedule(
        self, assignments: Sequence[tuple[RecipientId, datetime]]
    ) -> None: ...

    def count_claimed_between(self, start: datetime, end: datetime) -> int: ...

    def outcome_counts_between(
        self, start: datetime, end: datetime
    ) -> Mapping[RecipientStatus, int]: ...

    def transition(self, request: TransitionRequest) -> bool: ...

    def claim_due(self, request: ClaimRequest) -> ClaimOutcome: ...

    def finish_attempt(self, result: AttemptResult) -> None: ...

    def mark_stale_sending_for_review(self, now: datetime) -> int: ...

    def resolve_needs_review(
        self,
        recipient_id: RecipientId,
        to_status: RecipientStatus,
        now: datetime,
        send_at: datetime | None = None,
    ) -> bool: ...


class SuppressionRepository(Protocol):
    def add(
        self,
        email: EmailAddress,
        reason: SuppressionReason,
        created_at: datetime,
        source_campaign_id: CampaignId | None,
    ) -> bool: ...

    def contains(self, email: EmailAddress) -> bool: ...

    def filter_suppressed(
        self, emails: Sequence[EmailAddress]
    ) -> frozenset[EmailAddress]: ...

    def search(
        self, query: str, limit: int, offset: int
    ) -> tuple[Suppression, ...]: ...

    def count(self) -> int: ...


class TemplateRepository(Protocol):
    def get(self) -> TemplateRecord | None: ...

    def save(self, subject: str, body_text: str, now: datetime) -> None: ...


class AppStateRepository(Protocol):
    def get(self) -> AppState: ...

    def set_paused(self, paused: bool) -> None: ...

    def set_paused_by_guard(self, paused: bool) -> None: ...

    def set_license(
        self, status: LicenseStatus, reason: str | None, now: datetime
    ) -> None: ...

    def set_first_send_day(self, day: date) -> bool: ...


class AuditRepository(Protocol):
    def append(
        self, at: datetime, actor: str, action: str, detail: Mapping[str, str]
    ) -> None: ...

    def recent(self, limit: int) -> tuple[AuditEntry, ...]: ...


class UserRepository(Protocol):
    def create(
        self,
        email: EmailAddress,
        role: UserRole,
        password_hash: str | None,
        now: datetime,
    ) -> UserId: ...

    def get_by_email(self, email: EmailAddress) -> User | None: ...

    def get_by_id(self, user_id: UserId) -> User | None: ...

    def set_locked_until(
        self, user_id: UserId, locked_until: datetime | None
    ) -> None: ...

    def set_password_hash(self, user_id: UserId, password_hash: str | None) -> None: ...


class OtpChallengeRepository(Protocol):
    def create(
        self,
        user_id: UserId,
        code_hash: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> OtpChallengeId: ...

    def latest_for_user(self, user_id: UserId) -> OtpChallenge | None: ...

    def record_attempt(
        self,
        challenge_id: OtpChallengeId,
        attempts: int,
        last_attempt_at: datetime,
    ) -> None: ...

    def consume(self, challenge_id: OtpChallengeId, consumed_at: datetime) -> None: ...


class SessionRepository(Protocol):
    def create(self, record: SessionRecord) -> None: ...

    def get(self, id_hash: SessionIdHash) -> SessionRecord | None: ...

    def touch(self, id_hash: SessionIdHash, last_seen_at: datetime) -> None: ...

    def delete(self, id_hash: SessionIdHash) -> None: ...

    def delete_for_user(self, user_id: UserId) -> None: ...


class ImportSkipRepository(Protocol):
    def add_many(self, campaign_id: CampaignId, rows: Sequence[SkippedRow]) -> None: ...

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[SkippedRow, ...]: ...


class ProviderEventRepository(Protocol):
    def record(
        self, sns_message_id: SnsMessageId, received_at: datetime, kind: str
    ) -> bool: ...

    def mark_processed(self, sns_message_id: SnsMessageId, now: datetime) -> None: ...


class UserConfigRepository(Protocol):
    def get(self) -> UserConfig | None: ...

    def save(self, config: UserConfig, now: datetime) -> None: ...


class SecretStore(Protocol):
    def get(self, name: SecretName) -> SecretValue | None: ...

    def set(self, name: SecretName, value: SecretValue) -> None: ...

    def delete(self, name: SecretName) -> None: ...


class UserConfigProvider(Protocol):
    def current(self) -> UserConfig | None: ...


class SesCredentialSource(Protocol):
    def credentials(self) -> SesCredentials | None: ...


class SesSetup(Protocol):
    @property
    def is_fake(self) -> bool: ...

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]: ...

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]: ...


class SesWizardRepository(Protocol):
    def get(self) -> SesWizardState: ...

    def save(self, state: SesWizardState, now: datetime) -> None: ...
