from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Protocol

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.application.sending_types import SendingDeps
from mailer.application.ses_wizard import SesWizardDeps, SesWizardService
from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.config import Settings
from mailer.domain.ports import AccountService, Clock, SecretStore, SesSetup
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.database import Database
from mailer.infra.db.ses_wizard_repository import SqliteSesWizardRepository
from mailer.infra.db.user_config_repository import SqliteUserConfigRepository
from mailer.infra.system.account_service import HttpAccountService
from mailer.infra.system.clock import SystemClock
from mailer.infra.system.dpapi_secret_store import build_secret_store
from mailer.infra.system.license_token import Ed25519LicenseVerifier


class HeartbeatSource(Protocol):
    @property
    def heartbeat(self) -> datetime | None: ...


def worker_heartbeat_age(
    worker: HeartbeatSource | None, clock: Clock
) -> Callable[[], float | None]:
    return partial(_worker_heartbeat_age, worker, clock)


def zero_heartbeat_age() -> float | None:
    return 0.0


def _worker_heartbeat_age(worker: HeartbeatSource | None, clock: Clock) -> float | None:
    if worker is None or worker.heartbeat is None:
        return None
    return max((clock.now() - worker.heartbeat).total_seconds(), 0.0)


def heartbeat_for(
    worker: HeartbeatSource, clock: Clock, worker_enabled: bool
) -> partial[datetime | None]:
    if worker_enabled:
        return partial(_worker_heartbeat, worker)
    return partial(_current_heartbeat, clock)


def _worker_heartbeat(worker: HeartbeatSource) -> datetime | None:
    return worker.heartbeat


def _current_heartbeat(clock: Clock) -> datetime | None:
    return clock.now()


def secret_store_path(settings: Settings) -> Path:
    if settings.secret_store_path:
        return Path(settings.secret_store_path)
    database_path = Path(settings.database_path)
    return database_path.with_name(database_path.name + ".secrets.json")


def secret_store(settings: Settings) -> SecretStore:
    return build_secret_store(secret_store_path(settings))


def user_config_service(
    settings: Settings, database: Database, clock: Clock | None = None
) -> UserConfigService:
    chosen_clock = clock if clock is not None else SystemClock()
    store = build_secret_store(secret_store_path(settings))
    repository = SqliteUserConfigRepository(database)
    audit = SqliteAuditRepository(database)
    deps = UserConfigDeps(repository, store, audit, database, chosen_clock)
    return UserConfigService(deps)


def account_gate(
    settings: Settings,
    database: Database,
    clock: Clock | None = None,
    service: AccountService | None = None,
) -> AccountGateService:
    chosen_clock = clock if clock is not None else SystemClock()
    chosen_service = service
    if chosen_service is None and settings.account_service_url:
        chosen_service = HttpAccountService(settings.account_service_url)
    deps = AccountGateDeps(
        chosen_service,
        build_secret_store(secret_store_path(settings)),
        chosen_clock,
        Ed25519LicenseVerifier(),
        SqliteAuditRepository(database),
        required=settings.account_gate_required,
    )
    return AccountGateService(deps)


def ses_wizard_service(
    settings: Settings,
    database: Database,
    sending: SendingDeps,
    clock: Clock,
    setup: SesSetup,
) -> SesWizardService:
    deps = SesWizardDeps(
        repository=SqliteSesWizardRepository(database),
        setup=setup,
        user_config=user_config_service(settings, database, clock),
        sending=sending,
        audit=SqliteAuditRepository(database),
        transactions=database,
        clock=clock,
    )
    return SesWizardService(deps)
