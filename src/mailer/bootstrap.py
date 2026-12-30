from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import cast

import uvicorn
from fastapi import FastAPI

from mailer.application.admin import AdminDeps
from mailer.application.auth import AuthDeps, seed_client_user, seed_developer_user
from mailer.application.campaigns import DEFAULT_TEMPLATE_BODY as DEFAULT_TEMPLATE_BODY
from mailer.application.campaigns import (
    DEFAULT_TEMPLATE_SUBJECT as DEFAULT_TEMPLATE_SUBJECT,
)
from mailer.application.campaigns_types import CampaignDeps
from mailer.application.sending import (
    SendingDeps,
    SendingMessageConfig,
    SendingPacingConfig,
    SendingRuntime,
    SendingStores,
    startup_recovery,
    tick,
)
from mailer.application.sending_types import DEFAULT_TICK_LIMIT, SendingAdapters
from mailer.application.status import StatusDeps
from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.bootstrap_support import account_gate as account_gate
from mailer.bootstrap_support import (
    heartbeat_for,
    worker_heartbeat_age,
    zero_heartbeat_age,
)
from mailer.bootstrap_support import secret_store as secret_store
from mailer.bootstrap_support import secret_store_path as secret_store_path
from mailer.bootstrap_support import ses_wizard_service as ses_wizard_service
from mailer.bootstrap_support import user_config_service as user_config_service
from mailer.config import Settings
from mailer.domain.guard import GuardConfig
from mailer.domain.import_types import ImportLimits
from mailer.domain.ports import (
    AccountService,
    Clock,
    IdentityChecker,
    MailGateway,
    RecipientFileReaders,
    Rng,
    SecretSource,
    SesSetup,
)
from mailer.domain.user_config import SesCredentials
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.backup import last_backup_at
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.import_skip_repository import SqliteImportSkipRepository
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.otp_repository import SqliteOtpChallengeRepository
from mailer.infra.db.process_lock import ProcessLock
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.session_repository import SqliteSessionRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.db.template_repository import SqliteTemplateRepository
from mailer.infra.db.user_repository import SqliteUserRepository
from mailer.infra.files.csv_export import CsvExporter
from mailer.infra.files.csv_reader import CsvRecipientReader
from mailer.infra.files.xlsx_reader import XlsxRecipientReader
from mailer.infra.mail.configured_gateway import ConfiguredSesGateway
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import SesMailGateway, build_ses_gateway
from mailer.infra.system.clock import SystemClock
from mailer.infra.system.encrypted_backup_service import (
    BackupDeps,
    EncryptedBackupService,
)
from mailer.infra.system.license import DbLicenseProvider, GatedLicenseProvider
from mailer.infra.system.passwords import Argon2PasswordHasher
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from mailer.infra.system.rng import SystemRng
from mailer.infra.system.secrets import SystemSecretSource
from mailer.infra.system.worker import Worker
from mailer.resources import migrations_directory
from mailer.runtime_config import (
    admin_config,
    auth_config,
    scheduler_config,
    seed_ses_secret,
    seed_user_config,
)
from mailer.web.app import AppDeps, create_app

MIGRATIONS_DIRECTORY = migrations_directory()


def open_database(settings: Settings, clock: Clock | None = None) -> Database:
    chosen_clock = clock if clock is not None else SystemClock()
    database = Database(Path(settings.database_path))
    backups = Path(settings.backup_directory)
    apply_migrations(database, MIGRATIONS_DIRECTORY, backups, chosen_clock.now())
    seed_database(settings, database, chosen_clock)
    return database


def seed_database(settings: Settings, database: Database, clock: Clock) -> None:
    now = clock.now()
    templates = SqliteTemplateRepository(database)
    if templates.get() is None:
        templates.save(DEFAULT_TEMPLATE_SUBJECT, DEFAULT_TEMPLATE_BODY, now)
    if settings.account_service_url:
        return
    users = SqliteUserRepository(database)
    seed_client_user(users, settings.client_email, now)
    seed_developer_user(users, settings.client_email, settings.admin_password_hash, now)
    service = user_config_service(settings, database, clock)
    service.seed(seed_user_config(settings), seed_ses_secret(settings))


def unsubscribe_deps(
    settings: Settings, database: Database, clock: Clock | None = None
) -> UnsubscribeDeps:
    chosen_clock = clock if clock is not None else SystemClock()
    secret = settings.unsubscribe_secret.encode()
    suppressions = SqliteSuppressionRepository(database)
    audit = SqliteAuditRepository(database)
    return UnsubscribeDeps(secret, suppressions, audit, database, chosen_clock)


def sending_deps(
    settings: Settings,
    database: Database,
    gateway: MailGateway,
    adapters: SendingAdapters | None = None,
) -> SendingDeps:
    chosen = adapters if adapters is not None else SendingAdapters()
    clock = chosen.clock
    app_state = SqliteAppStateRepository(database)
    chosen_clock = clock if clock is not None else SystemClock()
    chosen_rng = chosen.rng if chosen.rng is not None else SystemRng()
    stores = SendingStores(
        database,
        SqliteCampaignRepository(database),
        SqliteRecipientRepository(database),
        SqliteSuppressionRepository(database),
        SqliteAuditRepository(database),
    )
    chosen_gate = (
        chosen.gate
        if chosen.gate is not None
        else account_gate(settings, database, chosen_clock)
    )
    provider = GatedLicenseProvider(DbLicenseProvider(app_state), chosen_gate)
    runtime = SendingRuntime(app_state, provider, gateway, chosen_clock, chosen_rng)
    secret = settings.unsubscribe_secret.encode()
    message = SendingMessageConfig(secret, settings.public_base_url)
    pacing = SendingPacingConfig(
        scheduler_config(settings),
        settings.retry_attempts,
        settings.retry_backoff_minutes,
        settings.lateness_grace_minutes,
        DEFAULT_TICK_LIMIT,
        GuardConfig(
            settings.guard_min_sample,
            settings.guard_bounce_rate,
            settings.guard_complaint_rate,
        ),
    )
    service = user_config_service(settings, database, clock)
    return SendingDeps(stores, runtime, message, pacing, service)


def campaigns_deps(
    settings: Settings,
    database: Database,
    sending: SendingDeps,
    clock: Clock,
    rng: Rng | None = None,
) -> CampaignDeps:
    return CampaignDeps(
        campaigns=SqliteCampaignRepository(database),
        recipients=SqliteRecipientRepository(database),
        suppressions=SqliteSuppressionRepository(database),
        template=SqliteTemplateRepository(database),
        app_state=SqliteAppStateRepository(database),
        audit=SqliteAuditRepository(database),
        skips=SqliteImportSkipRepository(database),
        transactions=database,
        clock=clock,
        rng=rng if rng is not None else SystemRng(),
        scheduler_config=scheduler_config(settings),
        user_config=user_config_service(settings, database, clock),
        unsubscribe_secret=settings.unsubscribe_secret.encode(),
        public_base_url=settings.public_base_url,
        sending_deps=sending,
        exporter=CsvExporter(),
        limits=ImportLimits(max_valid_rows=settings.campaign_max),
        readers=RecipientFileReaders(CsvRecipientReader(), XlsxRecipientReader()),
    )


def build_worker(
    settings: Settings,
    database: Database,
    gateway: MailGateway,
    clock: Clock | None = None,
    rng: Rng | None = None,
) -> Worker:
    chosen_clock = clock if clock is not None else SystemClock()
    deps = sending_deps(settings, database, gateway, SendingAdapters(chosen_clock, rng))
    return Worker(partial(_tick_once, deps), partial(_recover_once, deps), chosen_clock)


@dataclass(frozen=True)
class AuthRuntime:
    sending: SendingDeps
    clock: Clock
    secrets: SecretSource


def admin_deps(
    settings: Settings, database: Database, clock: Clock, secrets: SecretSource
) -> AdminDeps:
    return AdminDeps(
        users=SqliteUserRepository(database),
        sessions=SqliteSessionRepository(database),
        app_state=SqliteAppStateRepository(database),
        audit=SqliteAuditRepository(database),
        transactions=database,
        clock=clock,
        secrets=secrets,
        hasher=Argon2PasswordHasher(),
        limiter=SingleProcessRateLimiter(clock),
        config=admin_config(settings),
        campaigns=SqliteCampaignRepository(database),
        suppressions=SqliteSuppressionRepository(database),
    )


def status_deps(
    settings: Settings,
    database: Database,
    gateway: MailGateway,
    clock: Clock,
    heartbeat_age: Callable[[], float | None],
) -> StatusDeps:
    identity = cast(IdentityChecker, gateway)
    service = user_config_service(settings, database, clock)
    backup = partial(last_backup_at, Path(settings.backup_directory))
    return StatusDeps(identity, service, heartbeat_age, backup, clock)


def auth_deps(settings: Settings, database: Database, runtime: AuthRuntime) -> AuthDeps:
    return AuthDeps(
        users=SqliteUserRepository(database),
        otps=SqliteOtpChallengeRepository(database),
        sessions=SqliteSessionRepository(database),
        app_state=SqliteAppStateRepository(database),
        audit=SqliteAuditRepository(database),
        transactions=database,
        sending=runtime.sending,
        clock=runtime.clock,
        secrets=runtime.secrets,
        rate_limiter=SingleProcessRateLimiter(runtime.clock),
        config=auth_config(settings),
        user_config=user_config_service(settings, database, runtime.clock),
    )


def build_gateway(
    settings: Settings, database: Database, clock: Clock | None = None
) -> MailGateway:
    if settings.mailer_gateway == "fake":
        return FakeMailGateway()
    service = user_config_service(settings, database, clock)
    return ConfiguredSesGateway(service, ses_gateway_for)


def ses_gateway_for(credentials: SesCredentials) -> SesMailGateway:
    key = credentials.access_key_id
    secret = credentials.secret
    return build_ses_gateway(
        credentials.region.value,
        access_key_id=key.value if key else None,
        secret_access_key=secret.value if secret else None,
    )


@dataclass(frozen=True)
class RuntimeAdapters:
    gateway: MailGateway | None = None
    clock: Clock | None = None
    rng: Rng | None = None
    secrets: SecretSource | None = None
    account_service: AccountService | None = None


def _tick_once(deps: SendingDeps) -> None:
    tick(deps)


def _recover_once(deps: SendingDeps) -> None:
    startup_recovery(deps)


@dataclass(frozen=True)
class AppRuntime:
    app: FastAPI
    sending_deps: SendingDeps
    worker: Worker
    database: Database


def build_app_runtime(
    settings: Settings,
    database: Database,
    adapters: RuntimeAdapters | None = None,
    worker_enabled: bool = True,
    local_only: bool = False,
) -> AppRuntime:
    chosen = adapters if adapters is not None else RuntimeAdapters()
    clock = chosen.clock if chosen.clock is not None else SystemClock()
    gateway = chosen.gateway
    if gateway is None:
        gateway = build_gateway(settings, database, clock)
    secrets = chosen.secrets if chosen.secrets is not None else SystemSecretSource()
    gate = account_gate(settings, database, clock, chosen.account_service)
    sending = sending_deps(
        settings, database, gateway, SendingAdapters(clock, chosen.rng, gate)
    )
    worker = Worker(
        partial(_tick_once, sending), partial(_recover_once, sending), clock
    )
    age = worker_heartbeat_age(worker, clock) if worker_enabled else zero_heartbeat_age
    status = status_deps(settings, database, gateway, clock, age)
    app_deps = AppDeps(
        unsubscribe=unsubscribe_deps(settings, database, clock),
        auth=auth_deps(settings, database, AuthRuntime(sending, clock, secrets)),
        campaigns=campaigns_deps(settings, database, sending, clock, chosen.rng),
        admin=admin_deps(settings, database, clock, secrets),
        status=status,
        user_config=user_config_service(settings, database, clock),
        ses_wizard=ses_wizard_service(
            settings, database, sending, clock, cast(SesSetup, gateway)
        ),
        account_gate=gate,
        backup=EncryptedBackupService(
            BackupDeps(
                database,
                secret_store(settings),
                secrets,
                SqliteAuditRepository(database),
                clock,
            )
        ),
        cookie_secure=settings.cookie_secure,
        database_ping=database.ping,
        worker_heartbeat=heartbeat_for(worker, clock, worker_enabled),
        worker=worker if worker_enabled else None,
        local_only=local_only,
    )
    return AppRuntime(create_app(app_deps), sending, worker, database)


def web_app(
    settings: Settings,
    database: Database,
    adapters: RuntimeAdapters | None = None,
    local_only: bool = False,
) -> FastAPI:
    return build_app_runtime(settings, database, adapters, local_only=local_only).app


HOST = "127.0.0.1"
PORT = 8000


def serve(settings: Settings) -> None:
    lock = ProcessLock(Path(settings.database_path))
    lock.acquire()
    database = open_database(settings)
    try:
        uvicorn.run(web_app(settings, database, local_only=True), host=HOST, port=PORT)
    finally:
        database.close()
        lock.close()
