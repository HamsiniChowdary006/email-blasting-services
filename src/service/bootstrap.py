from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI

from mailer.infra.system.clock import SystemClock
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from mailer.infra.system.secrets import SystemSecretSource
from service.application.types import ServiceConfig, ServiceDeps
from service.config import ServiceSettings, load_settings
from service.domain.ports import DnsResolver, DomainIntel, OtpMailer
from service.infra.adapters import (
    FakeOtpMailer,
    HttpDomainIntel,
    StubOtpMailer,
    UdpDnsResolver,
)
from service.infra.db import ServiceDatabase
from service.infra.repositories import (
    SqliteAccountRepository,
    SqliteAuditRepository,
    SqliteDocumentRepository,
    SqliteDocumentStore,
    SqliteLicenseRepository,
    SqliteOtpRepository,
)
from service.web.app import create_app


@dataclass(frozen=True)
class BuiltService:
    app: FastAPI
    deps: ServiceDeps
    database: ServiceDatabase


def build_service(
    config: ServiceConfig,
    database_path: Path,
    mailer: OtpMailer,
    dns: DnsResolver,
    intel: DomainIntel,
) -> BuiltService:
    database = ServiceDatabase(database_path)
    documents = SqliteDocumentRepository(database)
    clock = SystemClock()
    deps = ServiceDeps(
        accounts=SqliteAccountRepository(database),
        otps=SqliteOtpRepository(database),
        documents=documents,
        document_store=SqliteDocumentStore(documents),
        audit=SqliteAuditRepository(database),
        licenses=SqliteLicenseRepository(database),
        mailer=mailer,
        dns=dns,
        intel=intel,
        clock=clock,
        secrets=SystemSecretSource(),
        rate_limiter=SingleProcessRateLimiter(clock),
        config=config,
    )
    return BuiltService(create_app(deps), deps, database)


def build_from_settings(settings: ServiceSettings) -> BuiltService:
    mailer: OtpMailer
    if settings.otp_provider == "fake":
        mailer = FakeOtpMailer()
    else:
        mailer = StubOtpMailer(settings.otp_provider, settings.otp_provider_key_present)
    return build_service(
        settings.config,
        settings.database_path,
        mailer,
        UdpDnsResolver(),
        HttpDomainIntel(),
    )


def build_default() -> BuiltService:
    return build_from_settings(load_settings())
