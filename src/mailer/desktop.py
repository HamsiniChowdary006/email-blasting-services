import json
import logging
import secrets
import signal
import socket
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import Mapping, Protocol
from zoneinfo import ZoneInfo

import uvicorn

from mailer.bootstrap import AppRuntime, build_app_runtime, open_database
from mailer.config import Settings, process_environment
from mailer.config_validation import valid_account_service_url
from mailer.domain.errors import ProgrammerError
from mailer.domain.user_config import SecretName, SecretValue
from mailer.domain.values import EmailAddress
from mailer.infra.db.database import Database
from mailer.infra.db.process_lock import ProcessLock
from mailer.infra.system.dpapi_secret_store import DataProtector, build_secret_store
from mailer.infra.system.http_client import http_request

APP_DIRECTORY_NAME = "ClaimsMailer"
HOST = "127.0.0.1"
DEFAULT_ACCOUNT_SERVICE_URL = "https://accounts.agentsforyou.co"
UNSUBSCRIBE_SECRET_NAME = SecretName("unsubscribe_secret")
READY_TIMEOUT_SECONDS = 15.0
HTTP_OK = 200
STOP_TIMEOUT_SECONDS = 10.0

logger = logging.getLogger(__name__)


class WindowOpener(Protocol):
    def open(self, url: str) -> None: ...


class BrowserWindowOpener:
    def open(self, url: str) -> None:
        webbrowser.open(url)


class NullWindowOpener:
    def open(self, url: str) -> None:
        logger.info("Desktop app is running at %s", url)


@dataclass(frozen=True)
class DesktopPaths:
    root: Path
    database: Path
    backups: Path
    secret_store: Path
    log_file: Path
    runtime_file: Path

    @classmethod
    def under(cls, root: Path) -> "DesktopPaths":
        return cls(
            root=root,
            database=root / "claims-mailer.db",
            backups=root / "backups",
            secret_store=root / "secrets.json",
            log_file=root / "logs" / "desktop.log",
            runtime_file=root / "runtime.json",
        )


@dataclass(frozen=True)
class DesktopOptions:
    gateway: str = "ses"
    platform_name: str | None = None
    protector: DataProtector | None = None
    account_service_url: str = DEFAULT_ACCOUNT_SERVICE_URL


def app_data_root(
    environ: Mapping[str, str],
    platform_name: str | None = None,
    home: Path | None = None,
) -> Path:
    override = environ.get("CLAIMS_MAILER_APP_DATA", "").strip()
    if override:
        return Path(override)
    chosen_platform = platform_name if platform_name is not None else sys.platform
    chosen_home = home if home is not None else Path.home()
    if chosen_platform == "win32":
        local_app_data = environ.get("LOCALAPPDATA", "").strip()
        base = (
            Path(local_app_data)
            if local_app_data
            else chosen_home / "AppData" / "Local"
        )
    elif chosen_platform == "darwin":
        base = chosen_home / "Library" / "Application Support"
    else:
        xdg_data = environ.get("XDG_DATA_HOME", "").strip()
        base = Path(xdg_data) if xdg_data else chosen_home / ".local" / "share"
    return base / APP_DIRECTORY_NAME


def desktop_paths(
    environ: Mapping[str, str],
    platform_name: str | None = None,
    home: Path | None = None,
) -> DesktopPaths:
    return DesktopPaths.under(app_data_root(environ, platform_name, home))


def ensure_unsubscribe_secret(paths: DesktopPaths, options: DesktopOptions) -> str:
    store = build_secret_store(
        paths.secret_store, options.platform_name, options.protector
    )
    existing = store.get(UNSUBSCRIBE_SECRET_NAME)
    if existing is not None:
        return existing.value
    generated = secrets.token_hex(32)
    store.set(UNSUBSCRIBE_SECRET_NAME, SecretValue(generated))
    return generated


def desktop_settings(
    paths: DesktopPaths,
    unsubscribe_secret: str,
    gateway: str,
    account_service_url: str = DEFAULT_ACCOUNT_SERVICE_URL,
) -> Settings:
    if gateway not in ("ses", "fake"):
        raise ProgrammerError("CLAIMS_MAILER_GATEWAY must be ses or fake.")
    if account_service_url and not valid_account_service_url(account_service_url):
        raise ProgrammerError(
            "CLAIMS_MAILER_ACCOUNT_SERVICE_URL must be an https URL, or http "
            "on localhost for local development."
        )
    return Settings(
        send_timezone=ZoneInfo("UTC"),
        postal_address="Set your postal address in Settings",
        company_name="Your Business",
        sender_address=EmailAddress("hello@send.example.com"),
        reply_to_address=EmailAddress("hello@example.com"),
        public_base_url="https://example.com",
        unsubscribe_secret=unsubscribe_secret,
        client_email=EmailAddress("owner@example.com"),
        sns_topic_arn="arn:aws:sns:us-east-1:123456789012:claims-mailer",
        aws_region="us-east-1",
        database_path=str(paths.database),
        backup_directory=str(paths.backups),
        cookie_secure=False,
        mailer_gateway=gateway,
        from_name="Your Business",
        business_domain="example.com",
        secret_store_path=str(paths.secret_store),
        account_service_url=account_service_url,
        account_gate_required=True,
    )


def configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_file, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for previous in root_logger.handlers:
        previous.close()
    root_logger.handlers = [handler]
    if sys.stderr is not None:
        root_logger.addHandler(logging.StreamHandler(sys.stderr))


@dataclass
class DesktopHandle:
    url: str
    paths: DesktopPaths
    server: uvicorn.Server
    thread: threading.Thread
    runtime: AppRuntime
    database: Database
    lock: ProcessLock
    stopped: bool = field(default=False)

    def stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        self.server.should_exit = True
        self.thread.join(STOP_TIMEOUT_SECONDS)
        self.runtime.worker.stop()
        self.database.close()
        self.paths.runtime_file.unlink(missing_ok=True)
        self.lock.close()


def bind_local_socket() -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind((HOST, 0))
    listener.listen(128)
    return listener


def wait_until_ready(url: str) -> None:
    deadline = threading.Event()
    attempts = int(READY_TIMEOUT_SECONDS / 0.05)
    for _ in range(attempts):
        if healthz_ok(url):
            return
        deadline.wait(0.05)
    raise ProgrammerError(f"Desktop app did not become ready at {url}.")


def healthz_ok(url: str) -> bool:
    try:
        request = http_request(f"{url}/healthz")
        with urllib.request.urlopen(request, timeout=2) as response:
            return bool(response.status == HTTP_OK)
    except (OSError, urllib.error.URLError):
        return False


def write_runtime_file(paths: DesktopPaths, url: str) -> None:
    paths.runtime_file.write_text(json.dumps({"url": url}), encoding="utf-8")


def running_instance_url(paths: DesktopPaths) -> str | None:
    try:
        parsed: object = json.loads(paths.runtime_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("url"), str):
        url = parsed["url"]
        return url if url.startswith(f"http://{HOST}:") else None
    return None


def start_desktop(
    paths: DesktopPaths,
    opener: WindowOpener,
    options: DesktopOptions | None = None,
) -> DesktopHandle:
    chosen = options if options is not None else DesktopOptions()
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups.mkdir(parents=True, exist_ok=True)
    configure_logging(paths.log_file)
    lock = ProcessLock(paths.database)
    lock.acquire()
    try:
        return launch_locked(paths, opener, chosen, lock)
    except BaseException:
        lock.close()
        raise


def launch_locked(
    paths: DesktopPaths,
    opener: WindowOpener,
    options: DesktopOptions,
    lock: ProcessLock,
) -> DesktopHandle:
    settings = desktop_settings(
        paths,
        ensure_unsubscribe_secret(paths, options),
        options.gateway,
        options.account_service_url,
    )
    database = open_database(settings)
    listener = bind_local_socket()
    port = int(listener.getsockname()[1])
    url = f"http://{HOST}:{port}"
    runtime = build_app_runtime(settings, database, local_only=True)
    config = uvicorn.Config(
        runtime.app, host=HOST, port=port, log_config=None, access_log=False
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [listener]},
        name="claims-mailer-desktop",
        daemon=True,
    )
    thread.start()
    handle = DesktopHandle(url, paths, server, thread, runtime, database, lock)
    try:
        write_runtime_file(paths, url)
        wait_until_ready(url)
    except BaseException:
        handle.stop()
        raise
    logger.info("Desktop app ready at %s", url)
    try:
        opener.open(url)
    except OSError as error:
        logger.warning("Could not open the desktop window: %s", error)
    return handle


def opener_from_environment(environ: Mapping[str, str]) -> WindowOpener:
    if environ.get("CLAIMS_MAILER_NO_BROWSER", "").strip() == "1":
        return NullWindowOpener()
    return BrowserWindowOpener()


def run_desktop(
    environ: Mapping[str, str] | None = None,
    opener: WindowOpener | None = None,
) -> int:
    chosen_environ = environ if environ is not None else process_environment()
    paths = desktop_paths(chosen_environ)
    chosen_opener = (
        opener if opener is not None else opener_from_environment(chosen_environ)
    )
    options = DesktopOptions(
        gateway=chosen_environ.get("CLAIMS_MAILER_GATEWAY", "ses").strip(),
        account_service_url=desktop_account_service_url(chosen_environ),
    )
    try:
        handle = start_desktop(paths, chosen_opener, options)
    except ProgrammerError as error:
        existing_url = running_instance_url(paths)
        if existing_url is not None:
            chosen_opener.open(existing_url)
            return 0
        logger.error("%s", error)
        return 2
    install_signal_handlers(handle)
    try:
        while handle.thread.is_alive():
            handle.thread.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        handle.stop()
    return 0


def install_signal_handlers(handle: DesktopHandle) -> None:
    def request_exit(_signum: int, _frame: FrameType | None) -> None:
        handle.server.should_exit = True

    for signal_name in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(signal_name, request_exit)
        except (OSError, ValueError):
            logger.warning("Could not install a shutdown handler for %s", signal_name)


def main() -> int:
    return run_desktop()


if __name__ == "__main__":
    raise SystemExit(main())


def desktop_account_service_url(
    environ: Mapping[str, str], frozen: bool | None = None
) -> str:
    packaged = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if packaged:
        return DEFAULT_ACCOUNT_SERVICE_URL
    if "CLAIMS_MAILER_ACCOUNT_SERVICE_URL" not in environ:
        return DEFAULT_ACCOUNT_SERVICE_URL
    return environ["CLAIMS_MAILER_ACCOUNT_SERVICE_URL"].strip()
