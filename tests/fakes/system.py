from datetime import datetime

from mailer.domain.errors import Result, SendError
from mailer.domain.ports import LicenseStatus, RenderedMessage
from mailer.domain.values import ProviderMessageId


class FakeClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class FakeSecretSource:
    def token_bytes(self, length: int) -> bytes:
        return bytes(length)

    def numeric_code(self, digits: int) -> str:
        return "0" * digits


class FakeMailGateway:
    def __init__(self, result: Result[ProviderMessageId, SendError]) -> None:
        self.result = result
        self.messages: list[RenderedMessage] = []

    def send(self, message: RenderedMessage) -> Result[ProviderMessageId, SendError]:
        self.messages.append(message)
        return self.result


class FakeLicenseProvider:
    def __init__(self, value: LicenseStatus) -> None:
        self.value = value

    def status(self) -> LicenseStatus:
        return self.value
