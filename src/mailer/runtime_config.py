import hashlib

from mailer.application.admin import AdminConfig
from mailer.application.auth import AuthConfig
from mailer.config import Settings
from mailer.domain.rendering import SenderIdentity
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.screening import ScreeningIdentity


def scheduler_config(settings: Settings) -> SchedulerConfig:
    return SchedulerConfig(
        timezone=settings.send_timezone,
        window_start=settings.window_start,
        window_end=settings.window_end,
        sending_days=settings.sending_days,
        daily_cap=settings.daily_cap,
        min_batch=settings.min_batch,
        max_batch=settings.max_batch,
        min_gap_seconds=settings.min_gap_seconds,
        max_per_hour=settings.max_per_hour,
        ramp_caps=settings.ramp_caps,
        ramp_enabled=settings.ramp_enabled,
    )


def sender_identity(settings: Settings) -> SenderIdentity:
    return SenderIdentity(
        settings.sender_address,
        settings.reply_to_address,
        settings.company_name,
        settings.postal_address,
    )


def app_secret(settings: Settings) -> bytes:
    return hashlib.sha256(
        b"claims-mailer-app-secret:" + settings.unsubscribe_secret.encode()
    ).digest()


def auth_config(settings: Settings) -> AuthConfig:
    return AuthConfig(
        client_email=settings.client_email,
        sender_address=settings.sender_address,
        reply_to_address=settings.reply_to_address,
        company_name=settings.company_name,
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


def screening_identity(settings: Settings) -> ScreeningIdentity:
    return ScreeningIdentity(
        settings.company_name,
        settings.sender_address,
        settings.sender_address.value.partition("@")[2],
    )
