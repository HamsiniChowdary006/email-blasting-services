from dataclasses import fields
from datetime import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mailer.config import (
    ConfigurationError,
    Settings,
    load_settings,
    settings_environment_fields,
    settings_from_mapping,
)
from mailer.domain.values import EmailAddress


def valid_mapping() -> dict[str, str]:
    return {
        "SEND_TIMEZONE": "America/New_York",
        "POSTAL_ADDRESS": "123 Main Street, Boston, MA 02108",
        "COMPANY_NAME": "Example Company",
        "SENDER_ADDRESS": "sender@example.com",
        "REPLY_TO_ADDRESS": "reply@example.com",
        "PUBLIC_BASE_URL": "https://mailer.example.com",
        "UNSUBSCRIBE_SECRET": "unit-test-app-value-0123456789-abcd",
        "CLIENT_EMAIL": "client@example.com",
        "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
        "AWS_REGION": "us-east-1",
        "DATABASE_PATH": "./data/claims-mailer.db",
    }


def test_complete_mapping_builds_settings_with_architecture_defaults() -> None:
    settings = settings_from_mapping(valid_mapping())

    expected = {
        "postal_address": "123 Main Street, Boston, MA 02108",
        "company_name": "Example Company",
        "sender_address": EmailAddress("sender@example.com"),
        "reply_to_address": EmailAddress("reply@example.com"),
        "public_base_url": "https://mailer.example.com",
        "client_email": EmailAddress("client@example.com"),
        "sns_topic_arn": "arn:aws:sns:us-east-1:123456789012:events",
        "aws_region": "us-east-1",
        "database_path": "./data/claims-mailer.db",
        "daily_cap": 300,
        "campaign_max": 500,
        "window_start": time(8),
        "window_end": time(18),
        "sending_days": (0, 1, 2, 3, 4),
        "min_batch": 20,
        "max_batch": 150,
        "min_gap_seconds": 20,
        "max_per_hour": 75,
        "ramp_caps": (50, 100, 150, 200, 250, 300),
        "ramp_enabled": True,
        "retry_attempts": 3,
        "retry_backoff_minutes": (2, 10, 30),
        "lateness_grace_minutes": 30,
        "otp_digits": 6,
        "otp_expiry_minutes": 10,
        "otp_max_attempts": 5,
        "otp_lockout_minutes": 15,
        "session_idle_minutes": 60,
        "session_absolute_hours": 8,
        "guard_min_sample": 50,
        "guard_bounce_rate": 0.05,
        "guard_complaint_rate": 0.001,
        "recipient_retention_days": 90,
        "backup_interval_days": 1,
        "backup_retention_days": 14,
        "cookie_secure": True,
        "admin_password_hash": "",
        "mailer_gateway": "ses",
    }

    assert settings.send_timezone.key == "America/New_York"
    assert settings.unsubscribe_secret == "unit-test-app-value-0123456789-abcd"
    for name, value in expected.items():
        assert getattr(settings, name) == value


@pytest.mark.parametrize(
    "variable",
    [variable for variable, required in settings_environment_fields() if required],
)
def test_each_missing_required_variable_is_reported(variable: str) -> None:
    values = valid_mapping()
    values.pop(variable)

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert variable in str(raised.value)


def test_all_simultaneous_configuration_errors_are_reported() -> None:
    values = valid_mapping()
    values.update(
        SEND_TIMEZONE="not/a-zone",
        PUBLIC_BASE_URL="http://mailer.example.com",
        UNSUBSCRIBE_SECRET="too-short",
        CLIENT_EMAIL="not-an-address",
        DAILY_CAP="not-a-number",
    )

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    message = str(raised.value)
    for variable in (
        "SEND_TIMEZONE",
        "PUBLIC_BASE_URL",
        "UNSUBSCRIBE_SECRET",
        "CLIENT_EMAIL",
        "DAILY_CAP",
    ):
        assert variable in message


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PUBLIC_BASE_URL", "http://mailer.example.com"),
        ("PUBLIC_BASE_URL", "https://mailer.example.com:invalid"),
        ("SEND_TIMEZONE", "not/a-zone"),
        ("SENDER_ADDRESS", ".sender..name@example.com"),
        ("WINDOW_START", "18:00"),
        ("WINDOW_END", "08:00"),
        ("MIN_BATCH", "151"),
        ("RAMP_CAPS", "50,100,150,200,300,400,501"),
    ],
)
def test_invalid_boundary_values_name_the_setting(variable: str, value: str) -> None:
    values = valid_mapping()
    values[variable] = value

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert variable in str(raised.value)


@pytest.mark.parametrize(
    "variable",
    [
        "DAILY_CAP",
        "CAMPAIGN_MAX",
        "MIN_BATCH",
        "MAX_BATCH",
        "MIN_GAP_SECONDS",
        "MAX_PER_HOUR",
        "RETRY_ATTEMPTS",
        "LATENESS_GRACE_MINUTES",
        "OTP_DIGITS",
        "OTP_EXPIRY_MINUTES",
        "OTP_MAX_ATTEMPTS",
        "OTP_LOCKOUT_MINUTES",
        "SESSION_IDLE_MINUTES",
        "SESSION_ABSOLUTE_HOURS",
        "GUARD_MIN_SAMPLE",
        "RECIPIENT_RETENTION_DAYS",
        "BACKUP_INTERVAL_DAYS",
        "BACKUP_RETENTION_DAYS",
    ],
)
def test_positive_integer_settings_reject_zero(variable: str) -> None:
    values = valid_mapping()
    values[variable] = "0"

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert variable in str(raised.value)


@pytest.mark.parametrize("variable", ["RAMP_CAPS", "RETRY_BACKOFF_MINUTES"])
def test_positive_integer_lists_reject_zero(variable: str) -> None:
    values = valid_mapping()
    values[variable] = "1,0,3"

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert variable in str(raised.value)


def test_unsubscribe_secret_rejects_31_characters_and_accepts_32() -> None:
    values = valid_mapping()
    values["UNSUBSCRIBE_SECRET"] = "unit-test-app-value-012345678ab"

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert "UNSUBSCRIBE_SECRET" in str(raised.value)
    values["UNSUBSCRIBE_SECRET"] += "j"
    assert (
        settings_from_mapping(values).unsubscribe_secret
        == "unit-test-app-value-012345678abj"
    )


def test_secret_is_redacted_from_repr_and_str() -> None:
    secret = "secret-canary-do-not-display-123456"
    values = valid_mapping()
    values["UNSUBSCRIBE_SECRET"] = secret
    settings = settings_from_mapping(values)

    assert secret not in repr(settings)
    assert secret not in str(settings)


def test_real_environment_overrides_dotenv_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / ".env").write_text(
        'COMPANY_NAME="File Company"\nSEND_TIMEZONE=UTC\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MAILER_LOAD_DOTENV", "1")
    for key, value in valid_mapping().items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("COMPANY_NAME", "Environment Company")

    settings = load_settings()

    assert settings.company_name == "Environment Company"
    assert settings.send_timezone.key == "America/New_York"


def test_dotenv_file_is_ignored_when_opt_in_is_unset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / ".env").write_text(
        "COMPANY_NAME=File Company\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MAILER_LOAD_DOTENV", raising=False)
    for key, value in valid_mapping().items():
        monkeypatch.setenv(key, value)

    settings = load_settings()

    assert settings.company_name == "Example Company"


def test_dotenv_parser_keeps_quoted_values_and_does_not_interpolate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / ".env").write_text(
        'COMPANY_NAME="${UNEXPANDED} = literal"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MAILER_LOAD_DOTENV", "1")
    for key, value in valid_mapping().items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("COMPANY_NAME", raising=False)

    settings = load_settings()

    assert settings.company_name == "${UNEXPANDED} = literal"


def test_dotenv_parser_skips_comment_lines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / ".env").write_text(
        "# Required settings\n"
        "COMPANY_NAME=File Company\n"
        "# DAILY_CAP=250\n"
        "   # a note with leading spaces\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MAILER_LOAD_DOTENV", "1")
    for key, value in valid_mapping().items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("COMPANY_NAME", raising=False)
    monkeypatch.delenv("DAILY_CAP", raising=False)

    settings = load_settings()

    assert settings.company_name == "File Company"
    assert settings.daily_cap == settings_from_mapping(valid_mapping()).daily_cap


@given(st.dictionaries(st.text(max_size=40), st.text(max_size=100), max_size=30))
def test_random_garbage_values_never_raise_unexpected_errors(
    garbage: dict[str, str],
) -> None:
    values = valid_mapping()
    values.update(garbage)

    try:
        settings_from_mapping(values)
    except ConfigurationError:
        return


def test_auth_and_gateway_settings_parse() -> None:
    values = valid_mapping()
    values.update(
        COOKIE_SECURE="false",
        ADMIN_PASSWORD_HASH="$argon2id$example-hash",
        MAILER_GATEWAY="FAKE",
    )

    settings = settings_from_mapping(values)

    assert settings.cookie_secure is False
    assert settings.admin_password_hash == "$argon2id$example-hash"
    assert settings.mailer_gateway == "fake"
    assert "$argon2id$example-hash" not in repr(settings)


def test_unknown_mailer_gateway_names_the_setting() -> None:
    values = valid_mapping()
    values["MAILER_GATEWAY"] = "smtp"

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert "MAILER_GATEWAY" in str(raised.value)


def test_settings_environment_names_are_defined_on_settings_fields() -> None:
    declared = {item.name.upper() for item in fields(Settings)}

    assert declared == {variable for variable, _ in settings_environment_fields()}


def test_user_config_seed_settings_parse_and_hide_secret() -> None:
    values = valid_mapping()
    values.update(
        FROM_NAME="Example Team",
        BUSINESS_DOMAIN="example.com",
        AWS_ACCESS_KEY_ID="AKIAIOSFODNN7EXAMPLE",
        AWS_SECRET_ACCESS_KEY="canary-secret-value-1234567890",
    )

    settings = settings_from_mapping(values)

    assert settings.from_name == "Example Team"
    assert settings.business_domain == "example.com"
    assert settings.aws_access_key_id == "AKIAIOSFODNN7EXAMPLE"
    assert "canary-secret-value-1234567890" not in repr(settings)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DAILY_CAP", "301"),
        ("BUSINESS_DOMAIN", "other.example.org"),
        ("AWS_SECRET_ACCESS_KEY", "canary-secret-value-1234567890"),
        ("AWS_ACCESS_KEY_ID", "not-a-key"),
    ],
)
def test_invalid_user_config_seed_names_the_setting(variable: str, value: str) -> None:
    values = valid_mapping()
    values[variable] = value
    if variable == "DAILY_CAP":
        values["RAMP_CAPS"] = "50,300"

    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)

    assert variable in str(raised.value)


def test_account_service_url_accepts_https_and_localhost_http() -> None:
    values = valid_mapping()
    values["ACCOUNT_SERVICE_URL"] = "https://accounts.example.com/"
    assert (
        settings_from_mapping(values).account_service_url
        == "https://accounts.example.com"
    )
    values["ACCOUNT_SERVICE_URL"] = "http://127.0.0.1:8100"
    assert settings_from_mapping(values).account_service_url == "http://127.0.0.1:8100"


def test_account_service_url_rejects_plain_http_remote() -> None:
    values = valid_mapping()
    values["ACCOUNT_SERVICE_URL"] = "http://accounts.example.com"
    with pytest.raises(ConfigurationError) as raised:
        settings_from_mapping(values)
    assert "ACCOUNT_SERVICE_URL" in str(raised.value)
