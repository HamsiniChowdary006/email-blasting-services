from pathlib import Path

import pytest

from mailer.desktop import (
    DesktopOptions,
    DesktopPaths,
    app_data_root,
    desktop_settings,
    ensure_unsubscribe_secret,
)
from mailer.domain.errors import ProgrammerError

UNSUBSCRIBE_SECRET_LENGTH = 64


def test_app_data_root_uses_local_app_data_on_windows(tmp_path: Path) -> None:
    root = app_data_root(
        {"LOCALAPPDATA": str(tmp_path / "Local")}, "win32", tmp_path / "home"
    )

    assert root == tmp_path / "Local" / "ClaimsMailer"


def test_app_data_root_falls_back_under_home_on_windows(tmp_path: Path) -> None:
    root = app_data_root({}, "win32", tmp_path)

    assert root == tmp_path / "AppData" / "Local" / "ClaimsMailer"


def test_app_data_root_uses_xdg_data_home_on_linux(tmp_path: Path) -> None:
    root = app_data_root({"XDG_DATA_HOME": str(tmp_path / "data")}, "linux", tmp_path)

    assert root == tmp_path / "data" / "ClaimsMailer"
    assert app_data_root({}, "linux", tmp_path) == (
        tmp_path / ".local" / "share" / "ClaimsMailer"
    )


def test_app_data_root_override_wins(tmp_path: Path) -> None:
    override = tmp_path / "elsewhere"

    assert (
        app_data_root({"CLAIMS_MAILER_APP_DATA": str(override)}, "win32", tmp_path)
        == override
    )


def test_desktop_paths_keep_state_under_app_data(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path)

    assert paths.database == tmp_path / "claims-mailer.db"
    assert paths.backups == tmp_path / "backups"
    assert paths.secret_store == tmp_path / "secrets.json"
    assert paths.log_file == tmp_path / "logs" / "desktop.log"
    assert paths.runtime_file == tmp_path / "runtime.json"


def test_unsubscribe_secret_is_generated_once_and_persisted(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path / "app-data")
    paths.root.mkdir(parents=True)
    options = DesktopOptions(platform_name="linux")

    first = ensure_unsubscribe_secret(paths, options)
    second = ensure_unsubscribe_secret(paths, options)

    assert first == second
    assert len(first) == UNSUBSCRIBE_SECRET_LENGTH


def test_desktop_settings_reject_unknown_gateway(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path)

    with pytest.raises(ProgrammerError, match="CLAIMS_MAILER_GATEWAY"):
        desktop_settings(paths, "x" * 32, "carrier-pigeon")


def test_desktop_settings_default_to_production_account_service(
    tmp_path: Path,
) -> None:
    settings = desktop_settings(DesktopPaths.under(tmp_path), "x" * 32, "fake")
    assert settings.account_service_url == "https://accounts.agentsforyou.co"
