import pytest

from service.config import (
    ServiceConfigurationError,
    service_environment_fields,
    settings_from_mapping,
)

REMOTE_URL = (
    "postgresql://svc-user.test-ref:test-password"
    "@pooler.example.invalid:5432/postgres?sslmode=require"
)


def base_values() -> dict[str, str]:
    return {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
    }


def test_database_url_is_optional_and_sqlite_path_is_the_default() -> None:
    settings = settings_from_mapping(base_values())
    assert settings.database_url == ""
    assert str(settings.database_path) == "data/service.db"


def test_remote_database_url_with_sslmode_require_is_accepted() -> None:
    settings = settings_from_mapping(
        {**base_values(), "SERVICE_DATABASE_URL": REMOTE_URL}
    )
    assert settings.database_url == REMOTE_URL
    assert "test-password" not in repr(settings)


def test_postgres_scheme_alias_is_accepted() -> None:
    url = REMOTE_URL.replace("postgresql://", "postgres://", 1)
    settings = settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})
    assert settings.database_url == url


@pytest.mark.parametrize(
    "url",
    [
        "mysql://svc-user:test-password@pooler.example.invalid/postgres",
        "postgresql:///postgres?sslmode=require",
        "postgresql://pooler.example.invalid/postgres?sslmode=require",
        "postgresql://svc-user@pooler.example.invalid/postgres?sslmode=require",
        "postgresql://svc-user:test-password@pooler.example.invalid?sslmode=require",
        "postgresql://svc-user:test-password@pooler.example.invalid/?sslmode=require",
        "not a url",
        "postgresql://svc-user:test-password@pooler.example.invalid:99999/postgres"
        "?sslmode=require",
    ],
)
def test_malformed_database_url_is_refused(url: str) -> None:
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DATABASE_URL"):
        settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})


def test_remote_database_url_without_sslmode_is_refused() -> None:
    url = REMOTE_URL.replace("?sslmode=require", "")
    with pytest.raises(ServiceConfigurationError, match="sslmode=require"):
        settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})


@pytest.mark.parametrize("sslmode", ["disable", "allow", "prefer", "bogus"])
def test_remote_database_url_with_weak_or_unknown_sslmode_is_refused(
    sslmode: str,
) -> None:
    url = REMOTE_URL.replace("sslmode=require", f"sslmode={sslmode}")
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DATABASE_URL"):
        settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})


@pytest.mark.parametrize("sslmode", ["require", "verify-ca", "verify-full"])
def test_remote_database_url_with_strong_sslmode_is_accepted(sslmode: str) -> None:
    url = REMOTE_URL.replace("sslmode=require", f"sslmode={sslmode}")
    settings = settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})
    assert settings.database_url == url


def test_loopback_database_url_without_sslmode_is_allowed_in_development() -> None:
    url = "postgresql://svc-user:test-password@127.0.0.1:5432/postgres"
    settings = settings_from_mapping({**base_values(), "SERVICE_DATABASE_URL": url})
    assert settings.database_url == url


def test_production_refuses_database_url_without_sslmode_even_on_loopback() -> None:
    values = {
        **base_values(),
        "SERVICE_ENV": "production",
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "re_test_key",
        "SERVICE_OTP_FROM_ADDRESS": "codes@accounts.example.com",
        "SERVICE_DATABASE_URL": (
            "postgresql://svc-user:test-password@127.0.0.1:5432/postgres"
        ),
    }
    with pytest.raises(ServiceConfigurationError, match="sslmode=require"):
        settings_from_mapping(values)


def test_database_url_and_database_path_together_are_refused() -> None:
    values = {
        **base_values(),
        "SERVICE_DATABASE_URL": REMOTE_URL,
        "SERVICE_DATABASE_PATH": "./data/service.db",
    }
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DATABASE_PATH"):
        settings_from_mapping(values)


def test_placeholder_database_password_is_refused_in_production() -> None:
    values = {
        **base_values(),
        "SERVICE_ENV": "production",
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "re_test_key",
        "SERVICE_OTP_FROM_ADDRESS": "codes@accounts.example.com",
        "SERVICE_DATABASE_URL": REMOTE_URL.replace(
            "test-password", "replace-with-real-password"
        ),
    }
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DATABASE_URL"):
        settings_from_mapping(values)


def test_database_url_is_a_documented_environment_field() -> None:
    assert ("SERVICE_DATABASE_URL", False) in service_environment_fields()
