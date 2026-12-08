from functools import partial

from fastapi import FastAPI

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
from mailer.domain.ports import MailGateway
from mailer.domain.rendering import SenderIdentity
from mailer.domain.schedule_types import SchedulerConfig
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.system.clock import SystemClock
from mailer.infra.system.license import DbLicenseProvider
from mailer.infra.system.rng import SystemRng
from mailer.infra.system.worker import Worker
from mailer.web.app import create_app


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


def unsubscribe_deps(settings: Settings, database: Database) -> UnsubscribeDeps:
    return UnsubscribeDeps(
        settings.unsubscribe_secret.encode(),
        SqliteSuppressionRepository(database),
        SqliteAuditRepository(database),
        database,
        SystemClock(),
    )


def sending_deps(
    settings: Settings, database: Database, gateway: MailGateway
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
            SystemClock(),
            SystemRng(),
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
    settings: Settings, database: Database, gateway: MailGateway
) -> Worker:
    deps = sending_deps(settings, database, gateway)
    return Worker(
        partial(_tick_once, deps), partial(_recover_once, deps), SystemClock()
    )


def _tick_once(deps: SendingDeps) -> None:
    tick(deps)


def _recover_once(deps: SendingDeps) -> None:
    startup_recovery(deps)


def web_app(settings: Settings, database: Database) -> FastAPI:
    return create_app(unsubscribe_deps(settings, database), settings.company_name)
