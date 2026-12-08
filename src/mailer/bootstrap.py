import hashlib
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from mailer.application.auth import (
    AuthConfig,
    AuthDeps,
    seed_client_user,
    seed_developer_user,
)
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
from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.config import Settings
from mailer.domain.ports import Clock, MailGateway, Rng, SecretSource
from mailer.domain.rendering import SenderIdentity
from mailer.domain.schedule_types import SchedulerConfig
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.otp_repository import SqliteOtpChallengeRepository
from mailer.infra.db.process_lock import ProcessLock
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.session_repository import SqliteSessionRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.db.template_repository import SqliteTemplateRepository
from mailer.infra.db.user_repository import SqliteUserRepository
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import build_ses_gateway
from mailer.infra.system.clock import SystemClock
from mailer.infra.system.license import DbLicenseProvider
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from mailer.infra.system.rng import SystemRng
from mailer.infra.system.secrets import SystemSecretSource
from mailer.infra.system.worker import Worker
from mailer.web.app import AppDeps, create_app

MIGRATIONS_DIRECTORY = Path(__file__).parent / "infra" / "db" / "migrations"
DEFAULT_TEMPLATE_SUBJECT = "Following up"
DEFAULT_TEMPLATE_BODY = (
    "Hello {{first_name}},\n\n"
    "I am reaching out about your claim and would welcome a short "
    "conversation.\n\n"
    "Best regards"
)


def open_database(settings: Settings, clock: Clock | None = None) -> Database:
    chosen_clock = clock if clock is not None else SystemClock()
    database = Database(Path(settings.database_path))
    apply_migrations(
        database,
        MIGRATIONS_DIRECTORY,
        Path(settings.backup_directory),
        chosen_clock.now(),
    )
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


def scheduler_config(settings: Settings) -> SchedulerConfig:
    return SchedulerConfig(
        timezone=settings.send_timezone,
        window_start=settings.window_start,
        window_end=settings.window_end,
        sending_days=settings.sending_days,
        daily_cap=settings.daily_cap,
        min_batch=settings.min_batch,
        max_batch=settings.max_batch,
        min_gap_seconds=settings.min_gap_seconds,
        max_per_hour=settings.max_per_hour,
        ramp_caps=settings.ramp_caps,
        ramp_enabled=settings.ramp_enabled,
    )


def unsubscribe_deps(
    settings: Settings, database: Database, clock: Clock | None = None
) -> UnsubscribeDeps:
    return UnsubscribeDeps(
        settings.unsubscribe_secret.encode(),
        SqliteSuppressionRepository(database),
        SqliteAuditRepository(database),
        database,
        clock if clock is not None else SystemClock(),
    )


def sending_deps(
    settings: Settings,
    database: Database,
    gateway: MailGateway,
    clock: Clock | None = None,
    rng: Rng | None = None,
) -> SendingDeps:
    app_state = SqliteAppStateRepository(database)
    return SendingDeps(
        stores=SendingStores(
            database,
            SqliteCampaignRepository(database),
            SqliteRecipientRepository(database),
            SqliteSuppressionRepository(database),
            SqliteAuditRepository(database),
        ),
        runtime=SendingRuntime(
            app_state,
            DbLicenseProvider(app_state),
            gateway,
            clock if clock is not None else SystemClock(),
            rng if rng is not None else SystemRng(),
        ),
        message=SendingMessageConfig(
            SenderIdentity(
                settings.sender_address,
                settings.reply_to_address,
                settings.company_name,
                settings.postal_address,
            ),
            settings.unsubscribe_secret.encode(),
            settings.public_base_url,
        ),
        pacing=SendingPacingConfig(
            scheduler_config(settings),
            settings.retry_attempts,
            settings.retry_backoff_minutes,
            settings.lateness_grace_minutes,
            DEFAULT_TICK_LIMIT,
        ),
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


def auth_config(settings: Settings) -> AuthConfig:
    app_secret = hashlib.sha256(
        b"claims-mailer-app-secret:" + settings.unsubscribe_secret.encode()
    ).digest()
    return AuthConfig(
        client_email=settings.client_email,
        sender_address=settings.sender_address,
        reply_to_address=settings.reply_to_address,
        company_name=settings.company_name,
        app_secret=app_secret,
        otp_digits=settings.otp_digits,
        otp_expiry_minutes=settings.otp_expiry_minutes,
        otp_max_attempts=settings.otp_max_attempts,
        otp_lockout_minutes=settings.otp_lockout_minutes,
        session_idle_minutes=settings.session_idle_minutes,
        session_absolute_hours=settings.session_absolute_hours,
    )


@dataclass(frozen=True)
class AuthRuntime:
    sending: SendingDeps
    clock: Clock
    secrets: SecretSource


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
    )


def build_gateway(settings: Settings) -> MailGateway:
    if settings.mailer_gateway == "fake":
        return FakeMailGateway()
    return build_ses_gateway(settings.aws_region)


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


def web_app(
    settings: Settings, database: Database, adapters: RuntimeAdapters | None = None
) -> FastAPI:
    chosen = adapters if adapters is not None else RuntimeAdapters()
    clock = chosen.clock if chosen.clock is not None else SystemClock()
    gateway = chosen.gateway if chosen.gateway is not None else build_gateway(settings)
    secrets = chosen.secrets if chosen.secrets is not None else SystemSecretSource()
    sending = sending_deps(settings, database, gateway, clock, chosen.rng)
    worker = build_worker(settings, database, gateway, clock, chosen.rng)
    app_deps = AppDeps(
        unsubscribe=unsubscribe_deps(settings, database, clock),
        auth=auth_deps(settings, database, AuthRuntime(sending, clock, secrets)),
        company_name=settings.company_name,
        cookie_secure=settings.cookie_secure,
        database_ping=database.ping,
        worker_heartbeat=partial(_worker_heartbeat, worker),
        worker=worker,
    )
    return create_app(app_deps)


def _worker_heartbeat(worker: Worker) -> datetime | None:
    return worker.heartbeat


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
