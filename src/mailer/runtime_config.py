import hashlib

from mailer.application.admin import AdminConfig
from mailer.application.auth import AuthConfig
from mailer.config import Settings
from mailer.domain.errors import Err, ProgrammerError
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.user_config import (
    MAX_DAILY_CAP,
    SecretValue,
    UserConfig,
    UserConfigDraft,
    parse_secret_value,
    parse_user_config,
)


def scheduler_config(settings: Settings) -> SchedulerConfig:
    return SchedulerConfig(
        timezone=settings.send_timezone,
        window_start=settings.window_start,
        window_end=settings.window_end,
        sending_days=settings.sending_days,
        daily_cap=MAX_DAILY_CAP,
        min_batch=settings.min_batch,
        max_batch=settings.max_batch,
        min_gap_seconds=settings.min_gap_seconds,
        max_per_hour=settings.max_per_hour,
        ramp_caps=settings.ramp_caps,
        ramp_enabled=settings.ramp_enabled,
    )


def seed_user_config(settings: Settings) -> UserConfig:
    draft = UserConfigDraft(
        business_name=settings.company_name,
        business_domain=settings.business_domain
        or settings.sender_address.value.partition("@")[2],
        from_name=settings.from_name or settings.company_name,
        from_address=settings.sender_address.value,
        reply_to_address=settings.reply_to_address.value,
        postal_address=settings.postal_address,
        daily_cap=str(settings.daily_cap),
        ses_region=settings.aws_region,
        ses_access_key_id=settings.aws_access_key_id,
    )
    result = parse_user_config(draft)
    if isinstance(result, Err):
        fields = ", ".join(error.field for error in result.error)
        raise ProgrammerError(f"Seed sending settings are invalid: {fields}.")
    return result.value


def seed_ses_secret(settings: Settings) -> SecretValue | None:
    if not settings.aws_secret_access_key:
        return None
    result = parse_secret_value(settings.aws_secret_access_key)
    if isinstance(result, Err):
        raise ProgrammerError("Seed SES secret is invalid.")
    return result.value


def app_secret(settings: Settings) -> bytes:
    return hashlib.sha256(
        b"claims-mailer-app-secret:" + settings.unsubscribe_secret.encode()
    ).digest()


def auth_config(settings: Settings) -> AuthConfig:
    return AuthConfig(
        client_email=settings.client_email,
        app_secret=app_secret(settings),
        otp_digits=settings.otp_digits,
        otp_expiry_minutes=settings.otp_expiry_minutes,
        otp_max_attempts=settings.otp_max_attempts,
        otp_lockout_minutes=settings.otp_lockout_minutes,
        session_idle_minutes=settings.session_idle_minutes,
        session_absolute_hours=settings.session_absolute_hours,
    )


def admin_config(settings: Settings) -> AdminConfig:
    return AdminConfig(
        client_email=settings.client_email,
        app_secret=app_secret(settings),
        session_idle_minutes=settings.session_idle_minutes,
        session_absolute_hours=settings.session_absolute_hours,
        max_failures=settings.otp_max_attempts,
        lockout_minutes=settings.otp_lockout_minutes,
    )
