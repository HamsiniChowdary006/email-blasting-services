import math
from datetime import time
from typing import Mapping
from urllib.parse import SplitResult, urlsplit

from mailer.domain.placeholder_secrets import is_placeholder_secret

MIN_UNSUBSCRIBE_SECRET_LENGTH = 32
MAX_EMAIL_LENGTH = 254
MAX_EMAIL_LOCAL_LENGTH = 64
MAX_URL_PORT = 65535
WEEKDAYS = {
    "MONDAY": 0,
    "TUESDAY": 1,
    "WEDNESDAY": 2,
    "THURSDAY": 3,
    "FRIDAY": 4,
    "SATURDAY": 5,
    "SUNDAY": 6,
}


def required_text(
    values: Mapping[str, str],
    variable: str,
    issues: list[str],
    strip_value: bool = True,
) -> str:
    value = values.get(variable, "")
    if strip_value:
        value = value.strip()
    if not value:
        issues.append(f"{variable}: Set a non-empty value.")
    return value


def validate_required_values(
    values: Mapping[str, str],
    issues: list[str],
) -> None:
    public_base_url = values.get("PUBLIC_BASE_URL", "").strip()
    if public_base_url and not secure_base_url(public_base_url):
        issues.append("PUBLIC_BASE_URL: Use an absolute https URL.")
    unsubscribe_secret = values.get("UNSUBSCRIBE_SECRET", "")
    if unsubscribe_secret and len(unsubscribe_secret) < MIN_UNSUBSCRIBE_SECRET_LENGTH:
        issues.append("UNSUBSCRIBE_SECRET: Use at least 32 characters.")
    gateway = values.get("MAILER_GATEWAY", "ses").strip().lower()
    if gateway != "fake" and is_placeholder_secret(unsubscribe_secret):
        issues.append(
            "UNSUBSCRIBE_SECRET: placeholder or example values are refused "
            "with the ses gateway; generate a fresh random value."
        )


def secure_base_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        valid_url = (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
        )
        if not valid_url:
            return False
        port = parsed.port
        return port is None or 0 <= port <= MAX_URL_PORT
    except ValueError:
        return False


def positive_integer(
    values: Mapping[str, str],
    variable: str,
    default: int,
    issues: list[str],
) -> int:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    try:
        parsed = int(raw_value)
    except ValueError:
        issues.append(f"{variable}: Use a positive integer.")
        return default
    if parsed <= 0:
        issues.append(f"{variable}: Use a positive integer.")
        return default
    return parsed


def positive_integer_list(
    values: Mapping[str, str],
    variable: str,
    default: tuple[int, ...],
    issues: list[str],
) -> tuple[int, ...]:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    try:
        parsed = tuple(int(item.strip()) for item in raw_value.split(","))
    except ValueError:
        issues.append(f"{variable}: Use a comma-separated list of positive integers.")
        return default
    if not parsed or any(item <= 0 for item in parsed):
        issues.append(f"{variable}: Use a comma-separated list of positive integers.")
        return default
    if any(left >= right for left, right in zip(parsed, parsed[1:], strict=False)):
        issues.append(f"{variable}: Use values in strictly increasing order.")
        return default
    return parsed


def clock_time(
    values: Mapping[str, str],
    variable: str,
    default: time,
    issues: list[str],
) -> time:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    try:
        parsed = time.fromisoformat(raw_value)
    except ValueError:
        issues.append(f"{variable}: Use a valid 24-hour time such as 08:00.")
        return default
    if parsed.tzinfo is not None:
        issues.append(f"{variable}: Use local time without a timezone offset.")
        return default
    return parsed


def weekday_values(values: Mapping[str, str], issues: list[str]) -> tuple[int, ...]:
    raw_value = values.get("SENDING_DAYS")
    if raw_value is None:
        return (0, 1, 2, 3, 4)
    names = tuple(item.strip().upper() for item in raw_value.split(","))
    if not names or any(name not in WEEKDAYS for name in names):
        issues.append(
            "SENDING_DAYS: Use comma-separated weekday names from Monday to Sunday."
        )
        return (0, 1, 2, 3, 4)
    days = tuple(WEEKDAYS[name] for name in names)
    if len(days) != len(set(days)):
        issues.append("SENDING_DAYS: Do not repeat a weekday.")
        return (0, 1, 2, 3, 4)
    return days


def boolean_value(
    values: Mapping[str, str],
    variable: str,
    default: bool,
    issues: list[str],
) -> bool:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    issues.append(f"{variable}: Use true or false.")
    return default


def choice_value(
    values: Mapping[str, str],
    variable: str,
    default: str,
    choices: tuple[str, ...],
    issues: list[str],
) -> str:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized not in choices:
        issues.append(f"{variable}: Use one of {', '.join(choices)}.")
        return default
    return normalized


def fraction_value(
    values: Mapping[str, str],
    variable: str,
    default: float,
    issues: list[str],
) -> float:
    raw_value = values.get(variable)
    if raw_value is None:
        return default
    try:
        parsed = float(raw_value)
    except ValueError:
        issues.append(f"{variable}: Use a number greater than 0 and at most 1.")
        return default
    if not math.isfinite(parsed) or not 0 < parsed <= 1:
        issues.append(f"{variable}: Use a number greater than 0 and at most 1.")
        return default
    return parsed


def validate_window(
    window_start: time,
    window_end: time,
    issues: list[str],
) -> None:
    if window_start >= window_end:
        issues.append("WINDOW_START and WINDOW_END: Start must be before end.")


def validate_batches(
    min_batch: int,
    max_batch: int,
    issues: list[str],
) -> None:
    if min_batch > max_batch:
        issues.append("MIN_BATCH and MAX_BATCH: Minimum must not exceed maximum.")


def validate_ramp(
    ramp_caps: tuple[int, ...],
    daily_cap: int,
    issues: list[str],
) -> None:
    if any(cap > daily_cap for cap in ramp_caps):
        issues.append("RAMP_CAPS: Keep every ramp value at or below DAILY_CAP.")


def account_service_url_value(values: Mapping[str, str], issues: list[str]) -> str:
    value = values.get("ACCOUNT_SERVICE_URL", "").strip().rstrip("/")
    if not value:
        return ""
    if not valid_account_service_url(value):
        issues.append(
            "ACCOUNT_SERVICE_URL: Use an https URL, or http on localhost "
            "for local development."
        )
        return ""
    return value


def valid_account_service_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    if not clean_url_parts(parsed, port):
        return False
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and parsed.hostname in (
        "localhost",
        "127.0.0.1",
    )


def clean_url_parts(parsed: SplitResult, port: int | None) -> bool:
    if not parsed.hostname or parsed.username or parsed.password:
        return False
    if parsed.query or parsed.fragment:
        return False
    return port is None or 0 < port <= MAX_URL_PORT
