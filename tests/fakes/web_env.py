from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI

from mailer.application.admin import AdminDeps
from mailer.application.auth import AuthDeps
from mailer.application.campaigns_types import CampaignDeps
from mailer.application.sending_types import SendingAdapters, SendingDeps
from mailer.application.status import StatusDeps
from mailer.bootstrap import (
    AuthRuntime,
    account_gate,
    admin_deps,
    auth_deps,
    campaigns_deps,
    open_database,
    secret_store,
    sending_deps,
    ses_wizard_service,
    status_deps,
    unsubscribe_deps,
    user_config_service,
)
from mailer.bootstrap_support import worker_heartbeat_age
from mailer.config import Settings, settings_from_mapping
from mailer.domain.ports import LicenseStatus, SesSetup
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.database import Database
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.system.encrypted_backup_service import (
    BackupDeps,
    EncryptedBackupService,
)
from mailer.infra.system.passwords import Argon2PasswordHasher
from mailer.web.app import AppDeps, create_app
from tests.fakes.account_service import FakeAccountService
from tests.fakes.auth_env import SequencedSecretSource
from tests.fakes.rng import SeededRng
from tests.fakes.system import FakeClock

CLIENT_EMAIL = "client@example.com"
ADMIN_PASSWORD = "correct horse battery staple"
ADMIN_PASSWORD_HASH = Argon2PasswordHasher().hash(ADMIN_PASSWORD)


@dataclass
class WebEnv:
    app: FastAPI
    app_deps: AppDeps
    auth: AuthDeps
    sending: SendingDeps
    campaigns: CampaignDeps
    admin: AdminDeps
    status: StatusDeps
    gateway: FakeMailGateway
    clock: FakeClock
    database: Database
    app_state: SqliteAppStateRepository
    settings: Settings
    secrets: SequencedSecretSource
    account_service: FakeAccountService | None = None


def web_settings(
    tmp_path: Path, cookie_secure: bool = True, with_account_service: bool = False
) -> Settings:
    values = {
        "SEND_TIMEZONE": "UTC",
        "POSTAL_ADDRESS": "1 Main Street, Springfield, IL 62701",
        "COMPANY_NAME": "Claims Co",
        "SENDER_ADDRESS": "sender@send.example.com",
        "REPLY_TO_ADDRESS": "reply@example.com",
        "PUBLIC_BASE_URL": "https://mailer.example.com",
        "UNSUBSCRIBE_SECRET": "unit-test-app-value-0123456789-abcd",
        "CLIENT_EMAIL": CLIENT_EMAIL,
        "ADMIN_PASSWORD_HASH": ADMIN_PASSWORD_HASH,
        "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
        "AWS_REGION": "us-east-1",
        "DATABASE_PATH": str(tmp_path / "mailer.db"),
        "BACKUP_DIRECTORY": str(tmp_path / "backups"),
        "COOKIE_SECURE": "true" if cookie_secure else "false",
    }
    if with_account_service:
        values["ACCOUNT_SERVICE_URL"] = "https://accounts.example.test"
    return settings_from_mapping(values)


@dataclass(frozen=True)
class WebEnvOptions:
    cookie_secure: bool = True
    database_ok: bool = True
    with_heartbeat: bool = True
    ses_setup: SesSetup | None = None
    with_account_service: bool = False


def make_web_env(tmp_path: Path, options: WebEnvOptions | None = None) -> WebEnv:
    chosen = options if options is not None else WebEnvOptions()
    settings = web_settings(tmp_path, chosen.cookie_secure, chosen.with_account_service)
    clock = FakeClock(datetime(2026, 12, 8, 12, tzinfo=UTC))
    database = open_database(settings, clock)
    gateway = FakeMailGateway()
    secrets = SequencedSecretSource()
    rng = SeededRng(7)
    account_service = FakeAccountService(clock) if chosen.with_account_service else None
    gate = account_gate(settings, database, clock, account_service)
    sending = sending_deps(
        settings, database, gateway, SendingAdapters(clock, rng, gate)
    )
    auth = auth_deps(settings, database, AuthRuntime(sending, clock, secrets))
    campaigns = campaigns_deps(settings, database, sending, clock, rng)
    admin = admin_deps(settings, database, clock, secrets)
    status = status_deps(
        settings, database, gateway, clock, worker_heartbeat_age(None, clock)
    )
    app_state = SqliteAppStateRepository(database)
    app_deps = AppDeps(
        unsubscribe=unsubscribe_deps(settings, database, clock),
        auth=auth,
        campaigns=campaigns,
        admin=admin,
        status=status,
        user_config=user_config_service(settings, database, clock),
        ses_wizard=ses_wizard_service(
            settings,
            database,
            sending,
            clock,
            chosen.ses_setup if chosen.ses_setup is not None else gateway,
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
        database_ping=lambda: chosen.database_ok,
        worker_heartbeat=(lambda: clock.now()) if chosen.with_heartbeat else None,
        worker=None,
    )
    return WebEnv(
        app=create_app(app_deps),
        app_deps=app_deps,
        auth=auth,
        sending=sending,
        campaigns=campaigns,
        admin=admin,
        status=status,
        gateway=gateway,
        clock=clock,
        database=database,
        app_state=app_state,
        settings=settings,
        secrets=secrets,
        account_service=account_service,
    )


def suspend(env: WebEnv) -> None:
    env.app_state.set_license(LicenseStatus.SUSPENDED, "unpaid", env.clock.now())
