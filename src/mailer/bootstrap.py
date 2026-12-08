from fastapi import FastAPI

from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.config import Settings
from mailer.domain.schedule_types import SchedulerConfig
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.database import Database
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.system.clock import SystemClock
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


def web_app(settings: Settings, database: Database) -> FastAPI:
    return create_app(unsubscribe_deps(settings, database), settings.company_name)
