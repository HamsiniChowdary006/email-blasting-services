from mailer.domain.errors import Err
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.records import Account

HOURLY_WINDOW_SECONDS = 3600


def otp_send_rate_limited(deps: ServiceDeps, account: Account) -> Err[Failure] | None:
    if deps.config.otp_provider in ("fake", "dev"):
        return None
    config = deps.config
    if not deps.rate_limiter.allow(
        f"otp-send-cooldown:{int(account.id)}",
        1,
        config.otp_account_cooldown_seconds,
    ):
        return rate_limited()
    if not deps.rate_limiter.allow(
        f"otp-send-hourly:{int(account.id)}",
        config.otp_account_hourly_limit,
        HOURLY_WINDOW_SECONDS,
    ):
        return rate_limited()
    return None


def rate_limited() -> Err[Failure]:
    return Err(Failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many requests."))
