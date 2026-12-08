import os
from dataclasses import MISSING, dataclass, field, fields
from datetime import time
from pathlib import Path
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mailer.config_dotenv import read_dotenv
from mailer.config_validation import (
    boolean_value,
    choice_value,
    clock_time,
    fraction_value,
    positive_integer,
    positive_integer_list,
    required_text,
    validate_batches,
    validate_ramp,
    validate_required_values,
    validate_window,
    weekday_values,
)
from mailer.domain.errors import Err
from mailer.domain.values import EmailAddress, email_address


class ConfigurationError(ValueError):
    def __init__(self, issues: list[str]) -> None:
        self.issues = tuple(issues)
        super().__init__("Invalid configuration:\n" + "\n".join(issues))


@dataclass(frozen=True)
class Settings:
    send_timezone: ZoneInfo
    postal_address: str
    company_name: str
    sender_address: EmailAddress
    reply_to_address: EmailAddress
    public_base_url: str
    unsubscribe_secret: str = field(repr=False, metadata={"secret": True})
    client_email: EmailAddress
    sns_topic_arn: str
    aws_region: str
    database_path: str
    backup_directory: str = "./data/backups"
    daily_cap: int = 500
    campaign_max: int = 500
    window_start: time = time(8)
    window_end: time = time(18)
    sending_days: tuple[int, ...] = (0, 1, 2, 3, 4)
    min_batch: int = 20
    max_batch: int = 150
    min_gap_seconds: int = 20
    max_per_hour: int = 75
    ramp_caps: tuple[int, ...] = (50, 100, 150, 200, 300, 400, 500)
    ramp_enabled: bool = True
    retry_attempts: int = 3
    retry_backoff_minutes: tuple[int, ...] = (2, 10, 30)
    lateness_grace_minutes: int = 30
    otp_digits: int = 6
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 5
    otp_lockout_minutes: int = 15
    session_idle_minutes: int = 60
    session_absolute_hours: int = 8
    guard_min_sample: int = 50
    guard_bounce_rate: float = 0.05
    guard_complaint_rate: float = 0.001
    recipient_retention_days: int = 90
    backup_interval_days: int = 1
    backup_retention_days: int = 14
    cookie_secure: bool = True
    admin_password_hash: str = field(default="", repr=False, metadata={"secret": True})
    mailer_gateway: str = "ses"


def settings_environment_fields() -> tuple[tuple[str, bool], ...]:
    return tuple(
        (setting.name.upper(), setting.default is MISSING)
        for setting in fields(Settings)
    )


def settings_from_mapping(values: Mapping[str, str]) -> Settings:
    return _build_settings(values, [])


def load_settings() -> Settings:
    environment = dict(os.environ)
    if environment.get("MAILER_LOAD_DOTENV") != "1":
        return settings_from_mapping(environment)
    dotenv, dotenv_issues = read_dotenv(Path.cwd() / ".env")
    combined = {**dotenv, **environment}
    return _build_settings(combined, dotenv_issues)


def _build_settings(
    values: Mapping[str, str],
    initial_issues: list[str],
) -> Settings:
    issues = list(initial_issues)
    send_timezone = parse_timezone(values, issues)
    postal_address = required_text(values, "POSTAL_ADDRESS", issues)
    company_name = required_text(values, "COMPANY_NAME", issues)
    sender_address = configured_email_address(values, "SENDER_ADDRESS", issues)
    reply_to_address = configured_email_address(values, "REPLY_TO_ADDRESS", issues)
    public_base_url = required_text(values, "PUBLIC_BASE_URL", issues)
    unsubscribe_secret = required_text(
        values, "UNSUBSCRIBE_SECRET", issues, strip_value=False
    )
    client_email = configured_email_address(values, "CLIENT_EMAIL", issues)
    sns_topic_arn = required_text(values, "SNS_TOPIC_ARN", issues)
    aws_region = required_text(values, "AWS_REGION", issues)
    database_path = required_text(values, "DATABASE_PATH", issues)
    backup_directory = values.get("BACKUP_DIRECTORY", "./data/backups").strip()
    validate_required_values(values, issues)
    daily_cap = positive_integer(values, "DAILY_CAP", 500, issues)
    campaign_max = positive_integer(values, "CAMPAIGN_MAX", 500, issues)
    window_start = clock_time(values, "WINDOW_START", time(8), issues)
    window_end = clock_time(values, "WINDOW_END", time(18), issues)
    sending_days = weekday_values(values, issues)
    min_batch = positive_integer(values, "MIN_BATCH", 20, issues)
    max_batch = positive_integer(values, "MAX_BATCH", 150, issues)
    min_gap_seconds = positive_integer(values, "MIN_GAP_SECONDS", 20, issues)
    max_per_hour = positive_integer(values, "MAX_PER_HOUR", 75, issues)
    ramp_caps = positive_integer_list(
        values, "RAMP_CAPS", (50, 100, 150, 200, 300, 400, 500), issues
    )
    ramp_enabled = boolean_value(values, "RAMP_ENABLED", True, issues)
    retry_attempts = positive_integer(values, "RETRY_ATTEMPTS", 3, issues)
    retry_backoff = positive_integer_list(
        values, "RETRY_BACKOFF_MINUTES", (2, 10, 30), issues
    )
    lateness_grace = positive_integer(values, "LATENESS_GRACE_MINUTES", 30, issues)
    otp_digits = positive_integer(values, "OTP_DIGITS", 6, issues)
    otp_expiry = positive_integer(values, "OTP_EXPIRY_MINUTES", 10, issues)
    otp_max_attempts = positive_integer(values, "OTP_MAX_ATTEMPTS", 5, issues)
    otp_lockout = positive_integer(values, "OTP_LOCKOUT_MINUTES", 15, issues)
    session_idle = positive_integer(values, "SESSION_IDLE_MINUTES", 60, issues)
    session_absolute = positive_integer(values, "SESSION_ABSOLUTE_HOURS", 8, issues)
    guard = parse_guard_settings(values, issues)
    recipient_retention = positive_integer(
        values, "RECIPIENT_RETENTION_DAYS", 90, issues
    )
    backup_interval = positive_integer(values, "BACKUP_INTERVAL_DAYS", 1, issues)
    backup_retention = positive_integer(values, "BACKUP_RETENTION_DAYS", 14, issues)
    auth = parse_auth_settings(values, issues)
    validate_window(window_start, window_end, issues)
    validate_batches(min_batch, max_batch, issues)
    validate_ramp(ramp_caps, daily_cap, issues)
    if issues:
        raise ConfigurationError(issues)
    if send_timezone is None:
        raise ConfigurationError(["SEND_TIMEZONE: Use a valid IANA time zone name."])
    assert sender_address is not None
    assert reply_to_address is not None
    assert client_email is not None
    return Settings(
        send_timezone=send_timezone,
        postal_address=postal_address,
        company_name=company_name,
        sender_address=sender_address,
        reply_to_address=reply_to_address,
        public_base_url=public_base_url,
        unsubscribe_secret=unsubscribe_secret,
        client_email=client_email,
        sns_topic_arn=sns_topic_arn,
        aws_region=aws_region,
        database_path=database_path,
        backup_directory=backup_directory,
        daily_cap=daily_cap,
        campaign_max=campaign_max,
        window_start=window_start,
        window_end=window_end,
        sending_days=sending_days,
        min_batch=min_batch,
        max_batch=max_batch,
        min_gap_seconds=min_gap_seconds,
        max_per_hour=max_per_hour,
        ramp_caps=ramp_caps,
        ramp_enabled=ramp_enabled,
        retry_attempts=retry_attempts,
        retry_backoff_minutes=retry_backoff,
        lateness_grace_minutes=lateness_grace,
        otp_digits=otp_digits,
        otp_expiry_minutes=otp_expiry,
        otp_max_attempts=otp_max_attempts,
        otp_lockout_minutes=otp_lockout,
        session_idle_minutes=session_idle,
        session_absolute_hours=session_absolute,
        guard_min_sample=guard.min_sample,
        guard_bounce_rate=guard.bounce_rate,
        guard_complaint_rate=guard.complaint_rate,
        recipient_retention_days=recipient_retention,
        backup_interval_days=backup_interval,
        backup_retention_days=backup_retention,
        cookie_secure=auth.cookie_secure,
        admin_password_hash=auth.admin_password_hash,
        mailer_gateway=auth.mailer_gateway,
    )


@dataclass(frozen=True)
class GuardSettings:
    min_sample: int
    bounce_rate: float
    complaint_rate: float


@dataclass(frozen=True)
class AuthSettings:
    cookie_secure: bool
    admin_password_hash: str
    mailer_gateway: str


def parse_guard_settings(values: Mapping[str, str], issues: list[str]) -> GuardSettings:
    return GuardSettings(
        positive_integer(values, "GUARD_MIN_SAMPLE", 50, issues),
        fraction_value(values, "GUARD_BOUNCE_RATE", 0.05, issues),
        fraction_value(values, "GUARD_COMPLAINT_RATE", 0.001, issues),
    )


def parse_auth_settings(values: Mapping[str, str], issues: list[str]) -> AuthSettings:
    return AuthSettings(
        boolean_value(values, "COOKIE_SECURE", True, issues),
        values.get("ADMIN_PASSWORD_HASH", "").strip(),
        choice_value(values, "MAILER_GATEWAY", "ses", ("ses", "fake"), issues),
    )


def parse_timezone(
    values: Mapping[str, str],
    issues: list[str],
) -> ZoneInfo | None:
    name = required_text(values, "SEND_TIMEZONE", issues)
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (OSError, UnicodeEncodeError, ValueError, ZoneInfoNotFoundError):
        issues.append("SEND_TIMEZONE: Use a valid IANA time zone name.")
        return None


def configured_email_address(
    values: Mapping[str, str], variable: str, issues: list[str]
) -> EmailAddress | None:
    value = values.get(variable, "")
    result = email_address(value)
    if isinstance(result, Err):
        issues.append(f"{variable}: Use a valid email address.")
        return None
    return result.value
