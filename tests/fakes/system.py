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


class FakePasswordHasher:
    def hash(self, password: str) -> str:
        return f"fake-hash:{password}"

    def verify(self, password: str, stored_hash: str) -> bool:
        return stored_hash == f"fake-hash:{password}"


class FakeLicenseProvider:
    def __init__(self, value: LicenseStatus) -> None:
        self.value = value

    def status(self) -> LicenseStatus:
        return self.value

    def allows_sending_from(self, domain: str) -> bool:
        return self.value is LicenseStatus.ACTIVE
