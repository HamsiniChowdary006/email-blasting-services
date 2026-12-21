from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from tests.fakes.rng import SeededRng
from tests.fakes.system import FakeClock

from mailer.bootstrap import (
    RuntimeAdapters,
    build_app_runtime,
    open_database,
    web_app,
)
from mailer.config import Settings, settings_from_mapping
from mailer.infra.mail.fake_gateway import FakeMailGateway


def runtime_settings(tmp_path: Path) -> Settings:
    return settings_from_mapping(
        {
            "SEND_TIMEZONE": "UTC",
            "POSTAL_ADDRESS": "1 Main Street, Springfield, IL 62701",
            "COMPANY_NAME": "Claims Co",
            "SENDER_ADDRESS": "sender@send.example.com",
            "REPLY_TO_ADDRESS": "reply@example.com",
            "PUBLIC_BASE_URL": "https://mailer.example.com",
            "UNSUBSCRIBE_SECRET": "unit-test-app-value-0123456789-abcd",
            "CLIENT_EMAIL": "client@example.com",
            "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
            "AWS_REGION": "us-east-1",
            "DATABASE_PATH": str(tmp_path / "mailer.db"),
            "BACKUP_DIRECTORY": str(tmp_path / "backups"),
            "COOKIE_SECURE": "false",
            "MAILER_GATEWAY": "fake",
        }
    )


def test_build_app_runtime_bundles_app_sending_worker_and_database(
    tmp_path: Path,
) -> None:
    settings = runtime_settings(tmp_path)
    clock = FakeClock(datetime(2026, 12, 7, 13, tzinfo=UTC))
    gateway = FakeMailGateway()
    database = open_database(settings, clock)
    try:
        runtime = build_app_runtime(
            settings,
            database,
            RuntimeAdapters(gateway=gateway, clock=clock, rng=SeededRng(3)),
            worker_enabled=False,
        )
        assert isinstance(runtime.app, FastAPI)
        assert runtime.database is database
        assert runtime.sending_deps.runtime.gateway is gateway
        assert runtime.sending_deps.runtime.clock is clock
        assert runtime.worker.heartbeat is None
        assert isinstance(web_app(settings, database), FastAPI)
    finally:
        database.close()
