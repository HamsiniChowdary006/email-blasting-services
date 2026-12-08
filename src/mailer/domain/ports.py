from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol, Sequence, TypeVar

from mailer.domain.errors import Result, SendError
from mailer.domain.values import EmailAddress, ProviderMessageId

Item = TypeVar("Item")


class Clock(Protocol):
    def now(self) -> datetime: ...


class Rng(Protocol):
    def randint(self, low: int, high: int) -> int: ...

    def uniform(self, low: float, high: float) -> float: ...

    def shuffled(self, items: Sequence[Item]) -> list[Item]: ...


class SecretSource(Protocol):
    def token_bytes(self, length: int) -> bytes: ...

    def numeric_code(self, digits: int) -> str: ...


@dataclass(frozen=True)
class RenderedMessage:
    to: EmailAddress
    from_address: EmailAddress
    reply_to: EmailAddress
    subject: str
    text_body: str
    html_body: str
    headers: tuple[tuple[str, str], ...]


class MailGateway(Protocol):
    def send(
        self, message: RenderedMessage
    ) -> Result[ProviderMessageId, SendError]: ...


class LicenseStatus(Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class LicenseProvider(Protocol):
    def status(self) -> LicenseStatus: ...
