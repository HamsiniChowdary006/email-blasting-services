from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import (
    AccountCheck,
    Clock,
    IdentityCheck,
    IdentityChecker,
    UserConfigProvider,
)

CONFIGURATION = "configuration"
SENDER_VERIFIED = "sender_verified"
SENDING_APPROVED = "sending_approved"
AUTHENTICATION_RECORDS = "authentication_records"
WORKER_RUNNING = "worker_running"
LAST_BACKUP = "last_backup"
WORKER_STALE_SECONDS = 30.0
DKIM_SUCCESS = "SUCCESS"


@dataclass(frozen=True)
class StatusDeps:
    identity: IdentityChecker
    user_config: UserConfigProvider
    worker_heartbeat_age: Callable[[], float | None]
    last_backup_at: Callable[[], datetime | None]
    clock: Clock


@dataclass(frozen=True)
class StatusItem:
    key: str
    ok: bool
    detail: str
    at: datetime | None = None


def status_report(deps: StatusDeps) -> tuple[StatusItem, ...]:
    config = deps.user_config.current()
    if config is None:
        missing: Result[IdentityCheck, SendError] = Err(
            SendError(ErrorClass.CONFIGURATION, "SesNotConfigured", "Not saved.")
        )
        missing_account: Result[AccountCheck, SendError] = Err(
            SendError(ErrorClass.CONFIGURATION, "SesNotConfigured", "Not saved.")
        )
        return (
            StatusItem(CONFIGURATION, False, "not_configured"),
            sender_item(missing),
            approved_item(missing_account),
            authentication_item(missing),
            worker_item(deps),
            backup_item(deps),
        )
    identity = sender_identity(
        deps, config.from_address.value, config.business_domain.value
    )
    account = deps.identity.account_status()
    return (
        StatusItem(CONFIGURATION, True, "ok"),
        sender_item(identity),
        approved_item(account),
        authentication_item(identity),
        worker_item(deps),
        backup_item(deps),
    )


def sender_item(identity: Result[IdentityCheck, SendError]) -> StatusItem:
    if isinstance(identity, Err):
        return StatusItem(SENDER_VERIFIED, False, "identity_error")
    check = identity.value
    if check.is_fake:
        return StatusItem(SENDER_VERIFIED, check.verified_for_sending, "fake")
    detail = "verified" if check.verified_for_sending else "not_verified"
    return StatusItem(SENDER_VERIFIED, check.verified_for_sending, detail)


def approved_item(account: Result[AccountCheck, SendError]) -> StatusItem:
    if isinstance(account, Err):
        return StatusItem(SENDING_APPROVED, False, "account_error")
    check = account.value
    approved = check.production_access and check.sending_enabled
    if check.is_fake:
        return StatusItem(SENDING_APPROVED, approved, "fake")
    if approved:
        return StatusItem(SENDING_APPROVED, True, "approved")
    detail = "sandbox" if not check.production_access else "sending_disabled"
    return StatusItem(SENDING_APPROVED, False, detail)


def authentication_item(identity: Result[IdentityCheck, SendError]) -> StatusItem:
    if isinstance(identity, Err):
        return StatusItem(AUTHENTICATION_RECORDS, False, "identity_error")
    check = identity.value
    ok = check.dkim_status == DKIM_SUCCESS
    if check.is_fake:
        return StatusItem(AUTHENTICATION_RECORDS, ok, "fake")
    detail = "dkim_ok" if ok else "dkim_missing"
    return StatusItem(AUTHENTICATION_RECORDS, ok, detail)


def worker_item(deps: StatusDeps) -> StatusItem:
    age = deps.worker_heartbeat_age()
    if age is None:
        return StatusItem(WORKER_RUNNING, False, "worker_unknown")
    if age > WORKER_STALE_SECONDS:
        return StatusItem(WORKER_RUNNING, False, "worker_stale")
    return StatusItem(WORKER_RUNNING, True, "ok")


def backup_item(deps: StatusDeps) -> StatusItem:
    at = deps.last_backup_at()
    if at is None:
        return StatusItem(LAST_BACKUP, False, "no_backup")
    return StatusItem(LAST_BACKUP, True, "ok", at)


def sender_identity(
    deps: StatusDeps, from_address: str, business_domain: str
) -> Result[IdentityCheck, SendError]:
    from_domain = from_address.rpartition("@")[2]
    candidates = dict.fromkeys(
        (from_address, from_domain, f"send.{business_domain}", business_domain)
    )
    fallback: Result[IdentityCheck, SendError] | None = None
    for candidate in candidates:
        if not candidate:
            continue
        result = deps.identity.identity_status(candidate)
        if isinstance(result, Ok) and result.value.verified_for_sending:
            return result
        if fallback is None or isinstance(result, Ok):
            fallback = result
    assert fallback is not None
    return fallback
