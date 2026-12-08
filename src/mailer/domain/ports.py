from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping, Protocol, Sequence, TypeAlias, TypeVar

from mailer.domain import records
from mailer.domain.errors import Result, SendError
from mailer.domain.import_types import ImportFailure, ImportLimits, RawTable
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
from mailer.domain.rendering import RenderedMessage as RenderedMessage
from mailer.domain.states import RecipientStatus
from mailer.domain.transactional import TransactionalMessage as TransactionalMessage
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    ProviderMessageId,
    RecipientId,
    SnsMessageId,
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


class LicenseProvider(Protocol):
    def status(self) -> LicenseStatus: ...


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


class ProviderEventRepository(Protocol):
    def record(
        self, sns_message_id: SnsMessageId, received_at: datetime, kind: str
    ) -> bool: ...

    def mark_processed(self, sns_message_id: SnsMessageId, now: datetime) -> None: ...
