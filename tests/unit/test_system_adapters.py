import logging
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from tests.fakes.repositories import FakeAppStateRepository
from tests.fakes.system import FakeClock

from mailer.bootstrap import RuntimeAdapters, build_worker, sending_deps, web_app
from mailer.config import settings_from_mapping
from mailer.domain.errors import ProgrammerError
from mailer.domain.records import LicenseStatus
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.system.license import DbLicenseProvider
from mailer.infra.system.rng import SystemRng
from mailer.infra.system.secrets import SystemSecretSource
from mailer.infra.system.worker import Worker

NOW = datetime(2026, 3, 2, 8, tzinfo=UTC)
TOKEN_LENGTH = 16
CODE_DIGITS = 6


def route_paths(routes: Iterable[object]) -> set[str]:
    paths: set[str] = set()
    for route in routes:
        path = getattr(route, "path", "")
        if isinstance(path, str) and path:
            paths.add(path)
        included = getattr(route, "original_router", None)
        if included is not None:
            paths.update(route_paths(getattr(included, "routes", ())))
    return paths


def test_system_rng_is_deterministic_for_a_seed() -> None:
    first = SystemRng(7)
    second = SystemRng(7)

    assert [first.randint(1, 100) for _ in range(5)] == [
        second.randint(1, 100) for _ in range(5)
    ]


def test_system_rng_values_stay_in_bounds() -> None:
    rng = SystemRng(3)
    low, high = 2, 4
    fraction_low, fraction_high = 1.5, 2.5
    values = [rng.randint(low, high) for _ in range(50)]
    fractions = [rng.uniform(fraction_low, fraction_high) for _ in range(50)]

    assert all(low <= value <= high for value in values)
    assert all(fraction_low <= value <= fraction_high for value in fractions)


def test_system_rng_shuffled_returns_a_permutation() -> None:
    items = list(range(20))

    shuffled = SystemRng(9).shuffled(items)

    assert sorted(shuffled) == items
    assert items == list(range(20))


def test_system_secret_source_returns_requested_lengths() -> None:
    source = SystemSecretSource()

    token = source.token_bytes(TOKEN_LENGTH)
    code = source.numeric_code(CODE_DIGITS)

    assert len(token) == TOKEN_LENGTH
    assert len(code) == CODE_DIGITS
    assert code.isdigit()
    assert source.token_bytes(TOKEN_LENGTH) != token


def test_system_secret_source_rejects_invalid_sizes() -> None:
    source = SystemSecretSource()

    with pytest.raises(ProgrammerError):
        source.token_bytes(-1)
    with pytest.raises(ProgrammerError):
        source.numeric_code(0)


def test_db_license_provider_reads_app_state() -> None:
    app_state = FakeAppStateRepository()
    provider = DbLicenseProvider(app_state)

    assert provider.status() is LicenseStatus.ACTIVE
    app_state.set_license(LicenseStatus.SUSPENDED, "unpaid", NOW)
    assert provider.status() is LicenseStatus.SUSPENDED


def test_worker_run_once_ticks_and_records_heartbeat() -> None:
    calls: list[str] = []
    clock = FakeClock(NOW)
    worker = Worker(
        lambda: calls.append("tick"), lambda: calls.append("recover"), clock
    )

    worker.run_once()

    assert calls == ["tick"]
    assert worker.heartbeat == NOW


def test_worker_recovers_after_a_failed_tick() -> None:
    calls: list[str] = []
    clock = FakeClock(NOW)

    def failing_tick() -> None:
        raise RuntimeError("boom with jane@example.com inside")

    worker = Worker(failing_tick, lambda: calls.append("recover"), clock)

    worker.run_once()

    assert calls == ["recover"]
    assert worker.heartbeat == NOW


def test_worker_survives_a_failed_recovery(caplog: pytest.LogCaptureFixture) -> None:
    def failing_tick() -> None:
        raise RuntimeError("tick failed")

    def failing_recover() -> None:
        raise RuntimeError("recover failed")

    worker = Worker(failing_tick, failing_recover, FakeClock(NOW))

    with caplog.at_level(logging.ERROR):
        worker.run_once()

    assert worker.heartbeat == NOW
    assert "jane@example.com" not in caplog.text


def test_worker_start_recovers_first_then_ticks_until_stopped() -> None:
    calls: list[str] = []
    worker = Worker(
        lambda: calls.append("tick"),
        lambda: calls.append("recover"),
        FakeClock(NOW),
        interval_seconds=0.01,
    )

    worker.start()
    try:
        deadline = time.monotonic() + 2
        while worker.heartbeat is None and time.monotonic() < deadline:
            Event().wait(0.01)
    finally:
        worker.stop()

    assert calls[0] == "recover"
    assert "tick" in calls
    assert worker.is_alive() is False


def test_bootstrap_builds_sending_deps_and_worker(tmp_path: Path) -> None:
    settings = settings_from_mapping(valid_mapping(tmp_path))
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    try:
        deps = sending_deps(settings, database, FakeMailGateway())
        worker = build_worker(settings, database, FakeMailGateway())
        worker.run_once()
        app = web_app(settings, database, RuntimeAdapters(gateway=FakeMailGateway()))
        license_status = deps.runtime.license_provider.status()
        paths = route_paths(app.routes)
    finally:
        database.close()

    assert deps.pacing.retry_attempts == settings.retry_attempts
    assert deps.pacing.retry_backoff_minutes == settings.retry_backoff_minutes
    assert deps.message.sender.from_address == settings.sender_address
    assert license_status is LicenseStatus.ACTIVE
    assert worker.heartbeat is not None
    assert any(path.startswith("/unsubscribe/") for path in paths)
    assert "/login" in paths
    assert "/healthz" in paths


def test_worker_heartbeat_uses_the_clock_port() -> None:
    clock = FakeClock(NOW)
    worker = Worker(lambda: None, lambda: None, clock)

    worker.run_once()
    clock.value = NOW + timedelta(minutes=5)
    worker.run_once()

    assert worker.heartbeat == NOW + timedelta(minutes=5)


def valid_mapping(tmp_path: Path) -> dict[str, str]:
    return {
        "SEND_TIMEZONE": "UTC",
        "POSTAL_ADDRESS": "1 Main Street, Springfield, IL 62701",
        "COMPANY_NAME": "Claims Co",
        "SENDER_ADDRESS": "sender@send.example.com",
        "REPLY_TO_ADDRESS": "reply@example.com",
        "PUBLIC_BASE_URL": "https://mailer.example.com",
        "UNSUBSCRIBE_SECRET": "x" * 32,
        "CLIENT_EMAIL": "client@example.com",
        "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
        "AWS_REGION": "us-east-1",
        "DATABASE_PATH": str(tmp_path / "mailer.db"),
    }
