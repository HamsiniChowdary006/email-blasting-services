from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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
from mailer.application.sending_types import DEFAULT_TICK_LIMIT
from mailer.application.status import StatusDeps
from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.config import Settings
from mailer.domain.import_types import ImportLimits
from mailer.domain.ports import (
    Clock,
    IdentityChecker,
    MailGateway,
    RecipientFileReaders,
    Rng,
    SecretSource,
)
from mailer.domain.user_config import SesCredentials
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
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
from mailer.infra.db.user_config_repository import SqliteUserConfigRepository
from mailer.infra.db.user_repository import SqliteUserRepository
from mailer.infra.files.csv_export import CsvExporter
from mailer.infra.files.csv_reader import CsvRecipientReader
from mailer.infra.files.xlsx_reader import XlsxRecipientReader
from mailer.infra.mail.configured_gateway import ConfiguredSesGateway
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import SesMailGateway, build_ses_gateway
from mailer.infra.system.clock import SystemClock
from mailer.infra.system.dpapi_secret_store import build_secret_store
from mailer.infra.system.license import DbLicenseProvider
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
    users = SqliteUserRepository(database)
    seed_client_user(users, settings.client_email, now)
    seed_developer_user(users, settings.client_email, settings.admin_password_hash, now)
    templates = SqliteTemplateRepository(database)
    if templates.get() is None:
        templates.save(DEFAULT_TEMPLATE_SUBJECT, DEFAULT_TEMPLATE_BODY, now)
    service = user_config_service(settings, database, clock)
    service.seed(seed_user_config(settings), seed_ses_secret(settings))


def secret_store_path(settings: Settings) -> Path:
    if settings.secret_store_path:
        return Path(settings.secret_store_path)
    database_path = Path(settings.database_path)
    return database_path.with_name(database_path.name + ".secrets.json")


def user_config_service(
    settings: Settings, database: Database, clock: Clock | None = None
) -> UserConfigService:
    chosen_clock = clock if clock is not None else SystemClock()
    store = build_secret_store(secret_store_path(settings))
    repository = SqliteUserConfigRepository(database)
    audit = SqliteAuditRepository(database)
    deps = UserConfigDeps(repository, store, audit, database, chosen_clock)
    return UserConfigService(deps)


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
    clock: Clock | None = None,
    rng: Rng | None = None,
) -> SendingDeps:
    app_state = SqliteAppStateRepository(database)
    chosen_clock = clock if clock is not None else SystemClock()
    chosen_rng = rng if rng is not None else SystemRng()
    stores = SendingStores(
        database,
        SqliteCampaignRepository(database),
        SqliteRecipientRepository(database),
        SqliteSuppressionRepository(database),
        SqliteAuditRepository(database),
    )
    runtime = SendingRuntime(
        app_state, DbLicenseProvider(app_state), gateway, chosen_clock, chosen_rng
    )
    secret = settings.unsubscribe_secret.encode()
    message = SendingMessageConfig(secret, settings.public_base_url)
    pacing = SendingPacingConfig(
        scheduler_config(settings),
        settings.retry_attempts,
        settings.retry_backoff_minutes,
        settings.lateness_grace_minutes,
        DEFAULT_TICK_LIMIT,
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
    deps = sending_deps(settings, database, gateway, chosen_clock, rng)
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
    backup = partial(last_backup_at, settings)
    return StatusDeps(identity, service, heartbeat_age, backup, clock)


def worker_heartbeat_age(
    worker: Worker | None, clock: Clock
) -> Callable[[], float | None]:
    return partial(_worker_heartbeat_age, worker, clock)


def _zero_heartbeat_age() -> float | None:
    return 0.0


def _worker_heartbeat_age(worker: Worker | None, clock: Clock) -> float | None:
    if worker is None or worker.heartbeat is None:
        return None
    return max((clock.now() - worker.heartbeat).total_seconds(), 0.0)


def last_backup_at(settings: Settings) -> datetime | None:
    directory = Path(settings.backup_directory)
    if not directory.is_dir():
        return None
    stamps = [entry.stat().st_mtime for entry in directory.iterdir() if entry.is_file()]
    if not stamps:
        return None
    return datetime.fromtimestamp(max(stamps), tz=UTC)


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
) -> AppRuntime:
    chosen = adapters if adapters is not None else RuntimeAdapters()
    clock = chosen.clock if chosen.clock is not None else SystemClock()
    gateway = chosen.gateway
    if gateway is None:
        gateway = build_gateway(settings, database, clock)
    secrets = chosen.secrets if chosen.secrets is not None else SystemSecretSource()
    sending = sending_deps(settings, database, gateway, clock, chosen.rng)
    worker = Worker(
        partial(_tick_once, sending), partial(_recover_once, sending), clock
    )
    age = worker_heartbeat_age(worker, clock) if worker_enabled else _zero_heartbeat_age
    status = status_deps(settings, database, gateway, clock, age)
    app_deps = AppDeps(
        unsubscribe=unsubscribe_deps(settings, database, clock),
        auth=auth_deps(settings, database, AuthRuntime(sending, clock, secrets)),
        campaigns=campaigns_deps(settings, database, sending, clock, chosen.rng),
        admin=admin_deps(settings, database, clock, secrets),
        status=status,
        user_config=user_config_service(settings, database, clock),
        cookie_secure=settings.cookie_secure,
        database_ping=database.ping,
        worker_heartbeat=heartbeat_for(worker, clock, worker_enabled),
        worker=worker if worker_enabled else None,
    )
    return AppRuntime(create_app(app_deps), sending, worker, database)


def heartbeat_for(
    worker: Worker, clock: Clock, worker_enabled: bool
) -> partial[datetime | None]:
    if worker_enabled:
        return partial(_worker_heartbeat, worker)
    return partial(_current_heartbeat, clock)


def web_app(
    settings: Settings, database: Database, adapters: RuntimeAdapters | None = None
) -> FastAPI:
    return build_app_runtime(settings, database, adapters).app


def _worker_heartbeat(worker: Worker) -> datetime | None:
    return worker.heartbeat


def _current_heartbeat(clock: Clock) -> datetime | None:
    return clock.now()


HOST = "127.0.0.1"
PORT = 8000


def serve(settings: Settings) -> None:
    lock = ProcessLock(Path(settings.database_path))
    lock.acquire()
    database = open_database(settings)
    try:
        uvicorn.run(web_app(settings, database), host=HOST, port=PORT)
    finally:
        database.close()
        lock.close()
