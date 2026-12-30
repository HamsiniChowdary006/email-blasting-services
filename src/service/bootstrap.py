import logging
from dataclasses import dataclass

from fastapi import FastAPI

from mailer.infra.system.clock import SystemClock
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from mailer.infra.system.secrets import SystemSecretSource
from service.application.types import ServiceConfig, ServiceDeps
from service.config import ServiceSettings, load_settings
from service.domain.ports import DnsResolver, DomainIntel, IdentityProvider, OtpMailer
from service.infra.adapters import FakeOtpMailer, HttpDomainIntel
from service.infra.db import AccountDatabase, ServiceDatabase
from service.infra.didit import DiditIdentityProvider, DiditSettings
from service.infra.doh_dns import DohDnsResolver
from service.infra.otp_mail import (
    DevOtpMailer,
    OtpMailIdentity,
    ResendOtpMailer,
    build_ses_otp_mailer,
)
from service.infra.postgres_db import PostgresServiceDatabase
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

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BuiltService:
    app: FastAPI
    deps: ServiceDeps
    database: AccountDatabase


def database_from_settings(settings: ServiceSettings) -> AccountDatabase:
    if settings.database_url:
        return PostgresServiceDatabase(settings.database_url)
    return ServiceDatabase(settings.database_path)


def build_service(
    config: ServiceConfig,
    database: AccountDatabase,
    mailer: OtpMailer,
    dns: DnsResolver,
    intel: DomainIntel,
) -> BuiltService:
    documents = DocumentRepository(database)
    clock = SystemClock()
    deps = ServiceDeps(
        accounts=AccountRepository(database),
        otps=OtpRepository(database),
        documents=documents,
        document_store=DocumentStore(documents),
        audit=AuditRepository(database),
        licenses=LicenseRepository(database),
        mailer=mailer,
        dns=dns,
        intel=intel,
        clock=clock,
        secrets=SystemSecretSource(),
        rate_limiter=SingleProcessRateLimiter(clock),
        config=config,
        identity_sessions=IdentitySessionRepository(database),
        activation=ActivationRepository(database),
        identity_provider=identity_provider_from_config(config, clock),
    )
    return BuiltService(create_app(deps), deps, database)


def otp_mailer_from_settings(settings: ServiceSettings) -> OtpMailer:
    config = settings.config
    if settings.otp_provider == "dev":
        logger.warning(
            "OTP provider is dev: codes are logged and returned in API "
            "responses. Localhost testing only; never use in production."
        )
        return DevOtpMailer(config.otp_expiry_minutes)
    identity = OtpMailIdentity(
        settings.otp_from_address, config.product_name, config.otp_expiry_minutes
    )
    if settings.otp_provider == "resend":
        return ResendOtpMailer(settings.otp_api_key, identity)
    if settings.otp_provider == "ses":
        return build_ses_otp_mailer(settings.otp_region, identity)
    return FakeOtpMailer()


def build_from_settings(settings: ServiceSettings) -> BuiltService:
    return build_service(
        settings.config,
        database_from_settings(settings),
        otp_mailer_from_settings(settings),
        DohDnsResolver(),
        HttpDomainIntel(),
    )


def build_default() -> BuiltService:
    return build_from_settings(load_settings())


def identity_provider_from_config(
    config: ServiceConfig, clock: SystemClock
) -> IdentityProvider | None:
    if not config.identity_check_enabled:
        return None
    if not (
        config.didit_api_key
        and config.didit_workflow_id
        and config.didit_webhook_secret
    ):
        return None
    settings = DiditSettings(
        api_key=config.didit_api_key,
        workflow_id=config.didit_workflow_id,
        callback_url=config.didit_callback_url,
    )
    return DiditIdentityProvider(settings, clock)
