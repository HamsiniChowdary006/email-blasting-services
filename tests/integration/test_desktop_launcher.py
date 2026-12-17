import json
import urllib.request
from pathlib import Path

import pytest

from mailer.bootstrap import user_config_service
from mailer.desktop import (
    DesktopOptions,
    DesktopPaths,
    desktop_settings,
    ensure_unsubscribe_secret,
    run_desktop,
    start_desktop,
)
from mailer.domain.errors import Ok, ProgrammerError
from mailer.domain.user_config import UserConfigDraft
from mailer.infra.db.database import Database

HTTP_OK = 200
SAVED_DAILY_CAP = 120


class RecordingOpener:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def open(self, url: str) -> None:
        self.urls.append(url)


def get(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read().decode("utf-8")


def fake_options() -> DesktopOptions:
    return DesktopOptions(gateway="fake", platform_name="linux")


def test_launcher_serves_ui_on_random_local_port_and_shuts_down(
    tmp_path: Path,
) -> None:
    paths = DesktopPaths.under(tmp_path / "app-data")
    opener = RecordingOpener()
    handle = start_desktop(paths, opener, fake_options())
    try:
        assert handle.url.startswith("http://127.0.0.1:")
        assert opener.urls == [handle.url]
        health_status, health_body = get(f"{handle.url}/healthz")
        login_status, login_body = get(f"{handle.url}/login")
        setup_status, setup_body = get(f"{handle.url}/setup")
        css_status, _css_body = get(f"{handle.url}/static/app.css")
        runtime = json.loads(paths.runtime_file.read_text(encoding="utf-8"))
        worker_alive = handle.runtime.worker.is_alive()
    finally:
        handle.stop()

    assert health_status == HTTP_OK
    assert json.loads(health_body)["status"] == "degraded"
    assert json.loads(health_body)["license"] == "not_signed_in"
    assert login_status == HTTP_OK
    assert "Create an account" in login_body
    assert setup_status == HTTP_OK
    assert "Create an account" in setup_body
    assert "hello@send.example.com" not in setup_body
    assert css_status == HTTP_OK
    assert runtime == {"url": handle.url}
    assert worker_alive
    assert not handle.runtime.worker.is_alive()
    assert not handle.thread.is_alive()
    assert paths.database.is_file()
    assert paths.log_file.is_file()
    assert not paths.runtime_file.exists()


def test_second_launch_reopens_running_instance(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path / "app-data")
    handle = start_desktop(paths, RecordingOpener(), fake_options())
    second_opener = RecordingOpener()
    try:
        with pytest.raises(ProgrammerError, match="already running"):
            start_desktop(paths, RecordingOpener(), fake_options())
        exit_code = run_desktop(
            {
                "CLAIMS_MAILER_APP_DATA": str(paths.root),
                "CLAIMS_MAILER_GATEWAY": "fake",
            },
            second_opener,
        )
    finally:
        handle.stop()

    assert exit_code == 0
    assert second_opener.urls == [handle.url]


def test_saved_settings_persist_in_app_data_across_restarts(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path / "app-data")
    first = start_desktop(paths, RecordingOpener(), fake_options())
    first.stop()

    options = fake_options()
    settings = desktop_settings(
        paths, ensure_unsubscribe_secret(paths, options), "fake"
    )
    database = Database(paths.database)
    service = user_config_service(settings, database)
    saved = service.save(
        UserConfigDraft(
            business_name="Persisted Co",
            business_domain="persisted.example.com",
            from_name="Persisted Co",
            from_address="hello@send.persisted.example.com",
            reply_to_address="hello@persisted.example.com",
            postal_address="1 Main Street",
            daily_cap="120",
            ses_region="ap-south-1",
            ses_access_key_id="",
        ),
        "",
        False,
    )
    database.close()
    assert isinstance(saved, Ok)

    second = start_desktop(paths, RecordingOpener(), fake_options())
    try:
        status, _body = get(f"{second.url}/healthz")
    finally:
        second.stop()

    database = Database(paths.database)
    current = user_config_service(settings, database).current()
    database.close()
    assert status == HTTP_OK
    assert current is not None
    assert current.business_name == "Persisted Co"
    assert current.daily_cap.value == SAVED_DAILY_CAP
    assert current.ses_region.value == "ap-south-1"
