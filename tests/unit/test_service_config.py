import pytest

from mailer.domain.errors import Err
from service.config import ServiceConfigurationError, settings_from_mapping
from service.infra.adapters import StubOtpMailer


def test_settings_require_secret_and_admin_token() -> None:
    with pytest.raises(ServiceConfigurationError):
        settings_from_mapping({})
    settings = settings_from_mapping(
        {
            "SERVICE_APP_SECRET": "s" * 32,
            "SERVICE_ADMIN_TOKEN": "a" * 24,
            "SERVICE_OTP_PROVIDER": "resend",
        }
    )
    assert settings.otp_provider == "resend"
    assert not settings.otp_provider_key_present


def test_stub_mailer_never_sends() -> None:
    result = StubOtpMailer("ses", api_key_present=True).deliver_otp(
        "a@acme.example.com", "123456"
    )
    assert isinstance(result, Err)
    assert result.error.code == "otp_provider_not_wired"
