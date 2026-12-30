import hashlib
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Mapping

from mailer.domain.errors import Ok
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from service.application import activation
from service.application.types import ServiceConfig, ServiceDeps
from service.domain.activation import ChecklistItem
from service.domain.records import AccountId
from service.infra.adapters import FakeDnsResolver, FakeDomainIntel, FakeOtpMailer
from service.infra.db import ServiceDatabase
from service.infra.repositories import (
    AccountRepository,
    DocumentRepository,
    DocumentStore,
    OtpRepository,
)
from service.infra.repositories_records import (
    ActivationRepository,
    AuditRepository,
    IdentitySessionRepository,
    LicenseRepository,
)
from service.web.app import create_app
from tests.fakes.http_client import RunningServer
from tests.fakes.system import FakeClock

ADMIN_TOKEN = "fakeadmin"
START = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


class CountingSecretSource:
    def __init__(self) -> None:
        self.counter = 0

    def token_bytes(self, length: int) -> bytes:
        self.counter += 1
        return bytes([self.counter % 251 + 1]) * length

    def numeric_code(self, digits: int) -> str:
        return "123456"[:digits].ljust(digits, "0")


@dataclass
class ServiceEnv:
    deps: ServiceDeps
    database: ServiceDatabase
    mailer: FakeOtpMailer
    dns: FakeDnsResolver
    clock: FakeClock


def make_service_env(
    tmp_path: Path, intel: FakeDomainIntel | None = None
) -> ServiceEnv:
    database = ServiceDatabase(tmp_path / "service.db")
    documents = DocumentRepository(database)
    clock = FakeClock(START)
    mailer = FakeOtpMailer()
    dns = FakeDnsResolver()
    config = ServiceConfig(
        app_secret=b"test-secret-that-is-long-enough-123456",
        admin_token_hash=hashlib.sha256(ADMIN_TOKEN.encode()).hexdigest(),
        cookie_secure=False,
    )
    deps = ServiceDeps(
        accounts=AccountRepository(database),
        otps=OtpRepository(database),
        documents=documents,
        document_store=DocumentStore(documents),
        audit=AuditRepository(database),
        licenses=LicenseRepository(database),
        mailer=mailer,
        dns=dns,
        intel=intel or FakeDomainIntel(),
        clock=clock,
        secrets=CountingSecretSource(),
        rate_limiter=SingleProcessRateLimiter(clock),
        config=config,
        identity_sessions=IdentitySessionRepository(database),
        activation=ActivationRepository(database),
    )
    return ServiceEnv(deps, database, mailer, dns, clock)


@dataclass(frozen=True)
class JsonResponse:
    status: int
    body: dict[str, object]
    headers: Mapping[str, str]


class JsonClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> JsonResponse:
        data = json.dumps(payload).encode() if payload is not None else None
        all_headers = {"Content-Type": "application/json", **(headers or {})}
        return self.request_raw(method, path, data, all_headers)

    def request_raw(
        self,
        method: str,
        path: str,
        data: bytes | None,
        headers: dict[str, str],
    ) -> JsonResponse:
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return self._read(response.status, response.headers, response.read())
        except urllib.error.HTTPError as error:
            return self._read(error.code, error.headers, error.read())

    def _read(self, status: int, headers: object, raw: bytes) -> JsonResponse:
        parsed: object = json.loads(raw.decode() or "{}")
        body = parsed if isinstance(parsed, dict) else {}
        flat: dict[str, str] = {}
        items = getattr(headers, "items", None)
        if callable(items):
            for key, value in items():
                flat[str(key).lower()] = str(value)
        return JsonResponse(status, body, flat)


def running_client(env: ServiceEnv) -> RunningServer:
    return RunningServer(create_app(env.deps))


def bearer(token: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def sign_checklist(env: ServiceEnv, account_id: int) -> None:
    result = activation.sign_off_checklist(
        env.deps,
        AccountId(account_id),
        tuple((item, f"checked {item.value}") for item in ChecklistItem),
    )
    assert isinstance(result, Ok), result


def issue_activation_notice(env: ServiceEnv, account_id: int) -> None:
    result = activation.issue_activation_notice(
        env.deps, AccountId(account_id), "test-activation-notice"
    )
    assert isinstance(result, Ok), result
