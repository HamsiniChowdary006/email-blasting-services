import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping
from urllib.parse import SplitResult, parse_qs, urlsplit

from mailer.domain.errors import Err
from mailer.domain.placeholder_secrets import is_placeholder_secret
from mailer.domain.values import email_address
from service.application.types import ServiceConfig

OTP_PROVIDERS = frozenset({"fake", "dev", "ses", "resend"})
NON_DELIVERING_PROVIDERS = frozenset({"fake", "dev"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
MIN_SECRET_LENGTH = 32
MIN_ADMIN_TOKEN_LENGTH = 24
MAX_PORT = 65535
DATABASE_URL_SCHEMES = frozenset({"postgres", "postgresql"})
STRONG_SSLMODES = frozenset({"require", "verify-ca", "verify-full"})
KNOWN_SSLMODES = STRONG_SSLMODES | {"disable", "allow", "prefer"}


class ServiceConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class ServiceSettings:
    database_path: Path
    host: str
    port: int
    otp_provider: str
    otp_from_address: str
    otp_region: str
    otp_api_key: str = field(repr=False)
    config: ServiceConfig = field(repr=False)
    database_url: str = field(default="", repr=False)


def settings_from_mapping(values: Mapping[str, str]) -> ServiceSettings:
    issues: list[str] = []
    secret = values.get("SERVICE_APP_SECRET", "")
    if len(secret) < MIN_SECRET_LENGTH:
        issues.append("SERVICE_APP_SECRET: Use at least 32 characters.")
    admin_token = values.get("SERVICE_ADMIN_TOKEN", "")
    if len(admin_token) < MIN_ADMIN_TOKEN_LENGTH:
        issues.append("SERVICE_ADMIN_TOKEN: Use at least 24 characters.")
    environment = values.get("SERVICE_ENV", "").strip().lower()
    if environment not in ("", "development", "production"):
        issues.append("SERVICE_ENV: Use development or production.")
    provider = values.get("SERVICE_OTP_PROVIDER", "fake").strip().lower()
    if provider not in OTP_PROVIDERS:
        issues.append("SERVICE_OTP_PROVIDER: Use fake, dev, ses, or resend.")
    host = values.get("SERVICE_HOST", "127.0.0.1").strip()
    port = service_port(values, issues)
    cookie_secure = parse_cookie_secure(values, host, issues)
    identity_check_enabled = parse_identity_check_enabled(values, issues)
    retention_days = parse_retention_days(values, issues)
    didit_issues(values, identity_check_enabled, issues)
    database_url_issues(values, issues)
    otp_issues(values, provider, host, issues)
    production_issues(values, cookie_secure, issues)
    if issues:
        raise ServiceConfigurationError("; ".join(issues))
    return ServiceSettings(
        database_path=Path(values.get("SERVICE_DATABASE_PATH", "./data/service.db")),
        host=host,
        port=port,
        otp_provider=provider,
        otp_from_address=values.get("SERVICE_OTP_FROM_ADDRESS", "").strip().lower(),
        otp_region=otp_region(values),
        otp_api_key=values.get("SERVICE_OTP_API_KEY", "").strip(),
        database_url=values.get("SERVICE_DATABASE_URL", "").strip(),
        config=ServiceConfig(
            app_secret=secret.encode(),
            admin_token_hash=hashlib.sha256(admin_token.encode()).hexdigest(),
            product_name=values.get("SERVICE_PRODUCT_NAME", "Claims Mailer"),
            otp_provider=provider,
            cookie_secure=cookie_secure,
            identity_check_enabled=identity_check_enabled,
            didit_api_key=values.get("SERVICE_DIDIT_API_KEY", "").strip(),
            didit_workflow_id=values.get("SERVICE_DIDIT_WORKFLOW_ID", "").strip(),
            didit_webhook_secret=values.get("SERVICE_DIDIT_WEBHOOK_SECRET", "").strip(),
            didit_callback_url=values.get("SERVICE_DIDIT_CALLBACK_URL", "").strip(),
            identity_document_retention_days=retention_days,
        ),
    )


def parse_cookie_secure(
    values: Mapping[str, str], host: str, issues: list[str]
) -> bool:
    raw = values.get("SERVICE_COOKIE_SECURE", "true").strip().lower()
    if raw not in ("true", "false"):
        issues.append("SERVICE_COOKIE_SECURE: Use true or false.")
        return True
    if raw == "false" and host.lower() not in LOOPBACK_HOSTS:
        issues.append(
            "SERVICE_COOKIE_SECURE: false is only for local HTTP testing, "
            "so SERVICE_HOST must be loopback (127.0.0.1)."
        )
        return True
    return raw == "true"


def parse_identity_check_enabled(values: Mapping[str, str], issues: list[str]) -> bool:
    raw = values.get("SERVICE_IDENTITY_CHECK_ENABLED", "false").strip().lower()
    if raw not in ("true", "false"):
        issues.append("SERVICE_IDENTITY_CHECK_ENABLED: Use true or false.")
        return False
    return raw == "true"


def otp_issues(
    values: Mapping[str, str], provider: str, host: str, issues: list[str]
) -> None:
    if provider in NON_DELIVERING_PROVIDERS and host.lower() not in LOOPBACK_HOSTS:
        issues.append(
            "SERVICE_OTP_PROVIDER: fake and dev never deliver email and dev "
            "exposes codes, so SERVICE_HOST must be loopback (127.0.0.1); "
            "use ses or resend for a public bind."
        )
    if provider == "resend" and not values.get("SERVICE_OTP_API_KEY", "").strip():
        issues.append("SERVICE_OTP_API_KEY: Set the Resend API key.")
    if provider in ("ses", "resend"):
        from_address_issues(values, issues)
    if provider == "ses":
        ses_issues(values, issues)


def from_address_issues(values: Mapping[str, str], issues: list[str]) -> None:
    raw = values.get("SERVICE_OTP_FROM_ADDRESS", "").strip()
    if not raw:
        issues.append(
            "SERVICE_OTP_FROM_ADDRESS: Set the verified sender address for OTP email."
        )
    elif isinstance(email_address(raw), Err):
        issues.append("SERVICE_OTP_FROM_ADDRESS: Use a valid email address.")


def ses_issues(values: Mapping[str, str], issues: list[str]) -> None:
    if not otp_region(values):
        issues.append("SERVICE_OTP_REGION: Set the SES region, for example ap-south-1.")
    has_key_id = bool(values.get("AWS_ACCESS_KEY_ID", "").strip())
    has_secret = bool(values.get("AWS_SECRET_ACCESS_KEY", "").strip())
    if has_key_id != has_secret:
        issues.append(
            "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY: Set both, or "
            "neither to use the IAM role."
        )


def otp_region(values: Mapping[str, str]) -> str:
    region = values.get("SERVICE_OTP_REGION", "").strip()
    return region or values.get("AWS_REGION", "").strip()


def service_port(values: Mapping[str, str], issues: list[str]) -> int:
    if values.get("SERVICE_PORT", "").strip():
        return parse_port(values["SERVICE_PORT"], "SERVICE_PORT", issues)
    if values.get("PORT", "").strip():
        return parse_port(values["PORT"], "PORT", issues)
    return 8100


def parse_port(raw: str, name: str, issues: list[str]) -> int:
    try:
        port = int(raw)
    except ValueError:
        issues.append(f"{name}: Use a number.")
        return 8100
    if not 1 <= port <= MAX_PORT:
        issues.append(f"{name}: Use 1 to 65535.")
    return port


def service_environment_fields() -> tuple[tuple[str, bool], ...]:
    return (
        ("SERVICE_APP_SECRET", True),
        ("SERVICE_ADMIN_TOKEN", True),
        ("SERVICE_DATABASE_PATH", False),
        ("SERVICE_DATABASE_URL", False),
        ("SERVICE_HOST", False),
        ("SERVICE_PORT", False),
        ("SERVICE_PRODUCT_NAME", False),
        ("SERVICE_OTP_PROVIDER", False),
        ("SERVICE_OTP_API_KEY", False),
        ("SERVICE_OTP_FROM_ADDRESS", False),
        ("SERVICE_OTP_REGION", False),
        ("SERVICE_COOKIE_SECURE", False),
        ("SERVICE_ENV", False),
        ("SERVICE_IDENTITY_CHECK_ENABLED", False),
        ("SERVICE_DIDIT_API_KEY", False),
        ("SERVICE_DIDIT_WORKFLOW_ID", False),
        ("SERVICE_DIDIT_WEBHOOK_SECRET", False),
        ("SERVICE_DIDIT_CALLBACK_URL", False),
        ("SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS", False),
        ("PORT", False),
    )


def load_settings() -> ServiceSettings:
    return settings_from_mapping(dict(os.environ))


def environment_mapping() -> dict[str, str]:
    return dict(os.environ)


def production_shaped(environment: str, provider: str, host: str) -> bool:
    return (
        environment == "production"
        or provider in ("ses", "resend")
        or host.lower() not in LOOPBACK_HOSTS
    )


def production_issues(
    values: Mapping[str, str], cookie_secure: bool, issues: list[str]
) -> None:
    environment = values.get("SERVICE_ENV", "").strip().lower()
    provider = values.get("SERVICE_OTP_PROVIDER", "fake").strip().lower()
    host = values.get("SERVICE_HOST", "127.0.0.1").strip()
    if environment == "production":
        if not values.get("SERVICE_DATABASE_URL", "").strip():
            issues.append(
                "SERVICE_DATABASE_URL: production requires the hosted "
                "Postgres connection string; local SQLite is development only."
            )
        if provider in NON_DELIVERING_PROVIDERS:
            issues.append(
                "SERVICE_ENV: production requires SERVICE_OTP_PROVIDER ses or "
                "resend; dev and fake expose or swallow login codes."
            )
        if not cookie_secure:
            issues.append(
                "SERVICE_ENV: production requires SERVICE_COOKIE_SECURE=true, "
                "even behind a loopback reverse proxy."
            )
    if not production_shaped(environment, provider, host):
        return
    for name in ("SERVICE_APP_SECRET", "SERVICE_ADMIN_TOKEN"):
        if is_placeholder_secret(values.get(name, "")):
            issues.append(
                f"{name}: placeholder or example values are refused outside "
                "loopback development; generate a fresh random value."
            )


DIDIT_FIELDS = (
    "SERVICE_DIDIT_API_KEY",
    "SERVICE_DIDIT_WORKFLOW_ID",
    "SERVICE_DIDIT_WEBHOOK_SECRET",
)


def parse_retention_days(values: Mapping[str, str], issues: list[str]) -> int:
    raw = values.get("SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS", "30").strip()
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if days < 1:
        issues.append(
            "SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS: Use a positive number of days."
        )
        return 30
    return days


def didit_issues(
    values: Mapping[str, str], identity_enabled: bool, issues: list[str]
) -> None:
    environment = values.get("SERVICE_ENV", "").strip().lower()
    if environment != "production" or not identity_enabled:
        return
    missing = [name for name in DIDIT_FIELDS if not values.get(name, "").strip()]
    if missing:
        issues.append(
            "SERVICE_DIDIT: production identity checks require "
            + ", ".join(missing)
            + "; manual review fallback is development only."
        )
    for name in ("SERVICE_DIDIT_API_KEY", "SERVICE_DIDIT_WEBHOOK_SECRET"):
        if is_placeholder_secret(values.get(name, "")):
            issues.append(
                f"{name}: placeholder or example values are refused in "
                "production; use the real Didit value."
            )


def database_url_issues(values: Mapping[str, str], issues: list[str]) -> None:
    url = values.get("SERVICE_DATABASE_URL", "").strip()
    if not url:
        return
    if values.get("SERVICE_DATABASE_PATH", "").strip():
        issues.append(
            "SERVICE_DATABASE_URL: set either SERVICE_DATABASE_URL for "
            "Postgres or SERVICE_DATABASE_PATH for local SQLite, not both."
        )
    parts = parsed_database_url(url, issues)
    if parts is None or not parts.hostname or not parts.password:
        return
    if parts.path.strip("/") == "":
        issues.append("SERVICE_DATABASE_URL: include the database name after the host.")
    sslmode_issues(values, parts.hostname, parts.query, issues)
    if production_shaped_from_values(values) and is_placeholder_secret(parts.password):
        issues.append(
            "SERVICE_DATABASE_URL: placeholder or example passwords are "
            "refused outside loopback development; use the real database "
            "password from the provider."
        )


def parsed_database_url(url: str, issues: list[str]) -> SplitResult | None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        issues.append("SERVICE_DATABASE_URL: use a valid Postgres connection URL.")
        return None
    if parts.scheme.lower() not in DATABASE_URL_SCHEMES:
        issues.append("SERVICE_DATABASE_URL: use a postgresql:// connection URL.")
        return None
    if not parts.hostname or not parts.username or not parts.password:
        issues.append(
            "SERVICE_DATABASE_URL: include the user, password and host from "
            "the database provider connection string."
        )
        return None
    if port is not None and not 1 <= port <= MAX_PORT:
        issues.append("SERVICE_DATABASE_URL: use a valid port.")
    return parts


def production_shaped_from_values(values: Mapping[str, str]) -> bool:
    environment = values.get("SERVICE_ENV", "").strip().lower()
    provider = values.get("SERVICE_OTP_PROVIDER", "fake").strip().lower()
    host = values.get("SERVICE_HOST", "127.0.0.1").strip()
    return production_shaped(environment, provider, host)


def sslmode_issues(
    values: Mapping[str, str], database_host: str, query: str, issues: list[str]
) -> None:
    sslmodes = parse_qs(query).get("sslmode", [])
    sslmode = sslmodes[0].strip().lower() if sslmodes else ""
    if sslmode and sslmode not in KNOWN_SSLMODES:
        issues.append(
            "SERVICE_DATABASE_URL: sslmode must be require, verify-ca or verify-full."
        )
        return
    remote_database = database_host.lower() not in LOOPBACK_HOSTS
    if (remote_database or production_shaped_from_values(values)) and (
        sslmode not in STRONG_SSLMODES
    ):
        issues.append(
            "SERVICE_DATABASE_URL: append ?sslmode=require (or verify-ca / "
            "verify-full) so the database connection is encrypted; it is "
            "required for a remote database and in production."
        )
