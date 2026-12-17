import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from service.application.types import ServiceConfig

OTP_PROVIDERS = frozenset({"fake", "ses", "resend"})
MIN_SECRET_LENGTH = 32
MIN_ADMIN_TOKEN_LENGTH = 24
MAX_PORT = 65535


class ServiceConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class ServiceSettings:
    database_path: Path
    host: str
    port: int
    otp_provider: str
    otp_provider_key_present: bool
    config: ServiceConfig = field(repr=False)


def settings_from_mapping(values: Mapping[str, str]) -> ServiceSettings:
    issues: list[str] = []
    secret = values.get("SERVICE_APP_SECRET", "")
    if len(secret) < MIN_SECRET_LENGTH:
        issues.append("SERVICE_APP_SECRET: Use at least 32 characters.")
    admin_token = values.get("SERVICE_ADMIN_TOKEN", "")
    if len(admin_token) < MIN_ADMIN_TOKEN_LENGTH:
        issues.append("SERVICE_ADMIN_TOKEN: Use at least 24 characters.")
    provider = values.get("SERVICE_OTP_PROVIDER", "fake").strip().lower()
    if provider not in OTP_PROVIDERS:
        issues.append("SERVICE_OTP_PROVIDER: Use fake, ses, or resend.")
    port = parse_port(values.get("SERVICE_PORT", "8100"), issues)
    if issues:
        raise ServiceConfigurationError("; ".join(issues))
    key_present = bool(
        values.get("SERVICE_OTP_API_KEY", "") or values.get("AWS_ACCESS_KEY_ID", "")
    )
    return ServiceSettings(
        Path(values.get("SERVICE_DATABASE_PATH", "./data/service.db")),
        values.get("SERVICE_HOST", "127.0.0.1"),
        port,
        provider,
        key_present,
        ServiceConfig(
            app_secret=secret.encode(),
            admin_token_hash=hashlib.sha256(admin_token.encode()).hexdigest(),
            product_name=values.get("SERVICE_PRODUCT_NAME", "Claims Mailer"),
        ),
    )


def parse_port(raw: str, issues: list[str]) -> int:
    try:
        port = int(raw)
    except ValueError:
        issues.append("SERVICE_PORT: Use a number.")
        return 8100
    if not 1 <= port <= MAX_PORT:
        issues.append("SERVICE_PORT: Use 1 to 65535.")
    return port


def service_environment_fields() -> tuple[tuple[str, bool], ...]:
    return (
        ("SERVICE_APP_SECRET", True),
        ("SERVICE_ADMIN_TOKEN", True),
        ("SERVICE_DATABASE_PATH", False),
        ("SERVICE_HOST", False),
        ("SERVICE_PORT", False),
        ("SERVICE_OTP_PROVIDER", False),
        ("SERVICE_OTP_API_KEY", False),
    )


def load_settings() -> ServiceSettings:
    return settings_from_mapping(dict(os.environ))
