import pytest

from service.config import ServiceConfigurationError, settings_from_mapping

FROM_ADDRESS = "codes@accounts.example.com"
HOST_INJECTED_PORT = 10000
LOCAL_SERVICE_PORT = 8100


def base_values() -> dict[str, str]:
    return {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
    }


def test_settings_require_secret_and_admin_token() -> None:
    with pytest.raises(ServiceConfigurationError):
        settings_from_mapping({})


def test_unknown_otp_provider_is_rejected() -> None:
    values = {**base_values(), "SERVICE_OTP_PROVIDER": "pigeon"}
    with pytest.raises(ServiceConfigurationError, match="SERVICE_OTP_PROVIDER"):
        settings_from_mapping(values)


def test_resend_requires_api_key_and_from_address() -> None:
    values = {**base_values(), "SERVICE_OTP_PROVIDER": "resend"}
    with pytest.raises(ServiceConfigurationError) as raised:
        settings_from_mapping(values)
    assert "SERVICE_OTP_API_KEY" in str(raised.value)
    assert "SERVICE_OTP_FROM_ADDRESS" in str(raised.value)


def test_resend_settings_carry_key_and_from_address() -> None:
    settings = settings_from_mapping(
        {
            **base_values(),
            "SERVICE_OTP_PROVIDER": "resend",
            "SERVICE_OTP_API_KEY": "re_test_key",
            "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
            "SERVICE_HOST": "0.0.0.0",
        }
    )
    assert settings.otp_provider == "resend"
    assert settings.otp_api_key == "re_test_key"
    assert settings.otp_from_address == FROM_ADDRESS
    assert "re_test_key" not in repr(settings)


def test_ses_requires_from_address_and_region() -> None:
    values = {**base_values(), "SERVICE_OTP_PROVIDER": "ses"}
    with pytest.raises(ServiceConfigurationError) as raised:
        settings_from_mapping(values)
    assert "SERVICE_OTP_FROM_ADDRESS" in str(raised.value)
    assert "SERVICE_OTP_REGION" in str(raised.value)


def test_ses_settings_accept_region_or_aws_region_fallback() -> None:
    explicit = settings_from_mapping(
        {
            **base_values(),
            "SERVICE_OTP_PROVIDER": "ses",
            "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
            "SERVICE_OTP_REGION": "ap-south-1",
        }
    )
    assert explicit.otp_region == "ap-south-1"
    fallback = settings_from_mapping(
        {
            **base_values(),
            "SERVICE_OTP_PROVIDER": "ses",
            "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
            "AWS_REGION": "eu-west-1",
        }
    )
    assert fallback.otp_region == "eu-west-1"


def test_ses_rejects_half_an_aws_credential_pair() -> None:
    values = {
        **base_values(),
        "SERVICE_OTP_PROVIDER": "ses",
        "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
        "SERVICE_OTP_REGION": "ap-south-1",
        "AWS_ACCESS_KEY_ID": "AKIAEXAMPLE",
    }
    with pytest.raises(ServiceConfigurationError, match="AWS_SECRET_ACCESS_KEY"):
        settings_from_mapping(values)


def test_invalid_from_address_is_rejected() -> None:
    values = {
        **base_values(),
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "re_test_key",
        "SERVICE_OTP_FROM_ADDRESS": "not-an-email",
    }
    with pytest.raises(ServiceConfigurationError, match="SERVICE_OTP_FROM_ADDRESS"):
        settings_from_mapping(values)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_dev_provider_is_allowed_on_loopback(host: str) -> None:
    settings = settings_from_mapping(
        {**base_values(), "SERVICE_OTP_PROVIDER": "dev", "SERVICE_HOST": host}
    )
    assert settings.otp_provider == "dev"


@pytest.mark.parametrize("provider", ["dev", "fake"])
@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "accounts.example.com"])
def test_non_delivering_providers_refuse_non_loopback_bind(
    provider: str, host: str
) -> None:
    values = {
        **base_values(),
        "SERVICE_OTP_PROVIDER": provider,
        "SERVICE_HOST": host,
    }
    with pytest.raises(ServiceConfigurationError, match="loopback"):
        settings_from_mapping(values)


def test_host_injected_port_is_used_when_service_port_is_unset() -> None:
    settings = settings_from_mapping({**base_values(), "PORT": "10000"})
    assert settings.port == HOST_INJECTED_PORT


def test_service_port_wins_over_host_injected_port() -> None:
    settings = settings_from_mapping(
        {**base_values(), "SERVICE_PORT": "8100", "PORT": "10000"}
    )
    assert settings.port == LOCAL_SERVICE_PORT


def test_invalid_host_injected_port_names_port_in_the_error() -> None:
    with pytest.raises(ServiceConfigurationError, match="PORT: Use a number"):
        settings_from_mapping({**base_values(), "PORT": "not-a-port"})
