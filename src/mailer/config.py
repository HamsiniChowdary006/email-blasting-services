import os
from dataclasses import MISSING, dataclass, field, fields
from datetime import time
from pathlib import Path
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mailer.config_dotenv import read_dotenv
from mailer.config_validation import (
    account_service_url_value,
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
from mailer.domain.user_config import (
    ConfigErrorKind,
    UserConfigDraft,
    parse_secret_value,
    parse_user_config,
)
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
    daily_cap: int = 300
    campaign_max: int = 500
    window_start: time = time(8)
    window_end: time = time(18)
    sending_days: tuple[int, ...] = (0, 1, 2, 3, 4)
    min_batch: int = 20
    max_batch: int = 150
    min_gap_seconds: int = 20
    max_per_hour: int = 75
    ramp_caps: tuple[int, ...] = (50, 100, 150, 200, 250, 300)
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
    from_name: str = ""
    business_domain: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = field(
        default="", repr=False, metadata={"secret": True}
    )
    secret_store_path: str = ""
    account_service_url: str = ""
    account_gate_required: bool = False


def settings_environment_fields() -> tuple[tuple[str, bool], ...]:
    return tuple(
        (setting.name.upper(), setting.default is MISSING)
        for setting in fields(Settings)
    )


def settings_from_mapping(values: Mapping[str, str]) -> Settings:
    return _build_settings(values, [])


def process_environment() -> dict[str, str]:
    return dict(os.environ)


def load_settings() -> Settings:
    environment = process_environment()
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
    daily_cap = positive_integer(values, "DAILY_CAP", 300, issues)
    campaign_max = positive_integer(values, "CAMPAIGN_MAX", 500, issues)
    window_start = clock_time(values, "WINDOW_START", time(8), issues)
    window_end = clock_time(values, "WINDOW_END", time(18), issues)
    sending_days = weekday_values(values, issues)
    min_batch = positive_integer(values, "MIN_BATCH", 20, issues)
    max_batch = positive_integer(values, "MAX_BATCH", 150, issues)
    min_gap_seconds = positive_integer(values, "MIN_GAP_SECONDS", 20, issues)
    max_per_hour = positive_integer(values, "MAX_PER_HOUR", 75, issues)
    ramp_caps = positive_integer_list(
        values, "RAMP_CAPS", (50, 100, 150, 200, 250, 300), issues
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
    validate_user_config_seed(values, daily_cap, issues)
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
        from_name=values.get("FROM_NAME", "").strip(),
        business_domain=values.get("BUSINESS_DOMAIN", "").strip(),
        aws_access_key_id=values.get("AWS_ACCESS_KEY_ID", "").strip(),
        aws_secret_access_key=values.get("AWS_SECRET_ACCESS_KEY", "").strip(),
        secret_store_path=values.get("SECRET_STORE_PATH", "").strip(),
        account_service_url=auth.account_service_url,
        account_gate_required=auth.account_gate_required,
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
    account_service_url: str
    account_gate_required: bool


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
        account_service_url_value(values, issues),
        boolean_value(values, "ACCOUNT_GATE_REQUIRED", False, issues),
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


SEED_FIELD_VARIABLES = {
    "from_name": "FROM_NAME",
    "business_domain": "BUSINESS_DOMAIN",
    "from_address": "SENDER_ADDRESS",
    "daily_cap": "DAILY_CAP",
    "ses_access_key_id": "AWS_ACCESS_KEY_ID",
}


def validate_user_config_seed(
    values: Mapping[str, str], daily_cap: int, issues: list[str]
) -> None:
    sender = values.get("SENDER_ADDRESS", "").strip()
    draft = UserConfigDraft(
        business_name=values.get("COMPANY_NAME", ""),
        business_domain=values.get("BUSINESS_DOMAIN", "").strip()
        or sender.partition("@")[2],
        from_name=values.get("FROM_NAME", "").strip() or values.get("COMPANY_NAME", ""),
        from_address=sender,
        reply_to_address=values.get("REPLY_TO_ADDRESS", ""),
        postal_address=values.get("POSTAL_ADDRESS", ""),
        daily_cap=str(daily_cap),
        ses_region=values.get("AWS_REGION", ""),
        ses_access_key_id=values.get("AWS_ACCESS_KEY_ID", ""),
    )
    result = parse_user_config(draft)
    if isinstance(result, Err):
        for error in result.error:
            variable = SEED_FIELD_VARIABLES.get(error.field)
            if variable is None:
                continue
            if error.field == "from_address" and (
                error.kind is not ConfigErrorKind.DOMAIN_MISMATCH
            ):
                continue
            issues.append(seed_issue(variable, error.field))
    validate_seed_secret(values, issues)


def seed_issue(variable: str, field_name: str) -> str:
    if field_name == "from_address":
        return (
            "SENDER_ADDRESS: Use an address on BUSINESS_DOMAIN or one of "
            "its subdomains."
        )
    if field_name == "daily_cap":
        return "DAILY_CAP: Use a whole number from 1 to 300."
    return f"{variable}: Use a valid value for the sending settings."


def validate_seed_secret(values: Mapping[str, str], issues: list[str]) -> None:
    secret = values.get("AWS_SECRET_ACCESS_KEY", "").strip()
    access_key = values.get("AWS_ACCESS_KEY_ID", "").strip()
    if secret and not access_key:
        issues.append("AWS_ACCESS_KEY_ID: Set it together with AWS_SECRET_ACCESS_KEY.")
    if secret and isinstance(parse_secret_value(secret), Err):
        issues.append("AWS_SECRET_ACCESS_KEY: Use the secret from AWS IAM.")
