from datetime import datetime

from mailer.domain.ports import LicenseStatus
from mailer.infra.mail.fake_gateway import FakeMailGateway as FakeMailGateway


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


class FakeLicenseProvider:
    def __init__(self, value: LicenseStatus) -> None:
        self.value = value

    def status(self) -> LicenseStatus:
        return self.value
