import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.fakes.account_service import FakeAccountService
from tests.fakes.repositories import FakeAuditRepository, FakeTransactions
from tests.fakes.system import FakeClock
from tests.fakes.user_config import (
    FakeSecretStore,
    FakeUserConfigRepository,
    sample_draft,
)

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.config import ConfigurationError
from mailer.config import settings_from_mapping as mailer_settings
from mailer.desktop import (
    PLACEHOLDER_ACCOUNT_SERVICE_URL,
    DesktopOptions,
    DesktopPaths,
    desktop_account_service_url,
    desktop_settings,
)
from mailer.domain.account import GateKind, SignupDetails
from mailer.domain.errors import Err, Ok
from mailer.domain.ports import LicenseStatus
from mailer.domain.user_config import ConfigErrorKind
from mailer.infra.system.license_token import Ed25519LicenseVerifier
from service.config import ServiceConfigurationError
from service.config import settings_from_mapping as service_settings
from service.domain.records import Impersonation, RiskOutcome, Signals
from service.domain.risk import assess
from service.infra.adapters import (
    build_txt_query,
    parse_txt_response,
    registrable_domain,
)

START = datetime(2026, 12, 20, 12, tzinfo=UTC)
REAL_SECRET = "k7Q2m9Xv4Lp8Rz1Nw6Tb3Hs5Yd0Cf9Gj2"
REAL_TOKEN = "m4X8v2Kp9Qz7Lw3Nb6Ts1Hd5Yf0Rc"


def signals(age: int | None, live: bool | None, match: bool = True) -> Signals:
    return Signals(True, True, match, False, age, live, Impersonation.CLEAR)


@pytest.mark.parametrize(
    "age,live,match",
    [
        (None, True, True),
        (400, None, True),
        (90, True, True),
        (179, True, True),
        (400, True, False),
        (400, False, True),
    ],
)
def test_unknown_or_young_signals_never_auto_approve(
    age: int | None, live: bool | None, match: bool
) -> None:
    assert assess(signals(age, live, match)).outcome is RiskOutcome.GREY_ZONE


def test_aged_live_matching_domain_still_auto_approves() -> None:
    assert assess(signals(180, True)).outcome is RiskOutcome.AUTO_APPROVE
    assert assess(signals(400, True)).outcome is RiskOutcome.AUTO_APPROVE


@pytest.mark.parametrize(
    "domain,expected",
    [
        ("send.fresh.example.com", "example.com"),
        ("mail.acme.co.in", "acme.co.in"),
        ("acme.co.in", "acme.co.in"),
        ("x.y.acme.org.in", "acme.org.in"),
        ("alerts.bank.gov.in", "bank.gov.in"),
        ("www.acme.com", "acme.com"),
        ("acme.com", "acme.com"),
    ],
)
def test_registrable_domain(domain: str, expected: str) -> None:
    assert registrable_domain(domain) == expected


def service_values(**overrides: str) -> dict[str, str]:
    values = {"SERVICE_APP_SECRET": REAL_SECRET, "SERVICE_ADMIN_TOKEN": REAL_TOKEN}
    values.update(overrides)
    return values


def test_placeholder_secrets_rejected_when_provider_is_real() -> None:
    values = service_values(
        SERVICE_APP_SECRET="replace-with-at-least-32-random-characters",
        SERVICE_ADMIN_TOKEN="test-admin-token-24-chars",
        SERVICE_OTP_PROVIDER="resend",
        SERVICE_OTP_API_KEY="re_live_key_for_test",
        SERVICE_OTP_FROM_ADDRESS="codes@accounts.example.com",
    )
    with pytest.raises(ServiceConfigurationError) as raised:
        service_settings(values)
    assert "SERVICE_APP_SECRET" in str(raised.value)
    assert "SERVICE_ADMIN_TOKEN" in str(raised.value)
    assert "placeholder" in str(raised.value)


def test_placeholder_secrets_rejected_on_public_bind() -> None:
    values = service_values(
        SERVICE_APP_SECRET="x" * 40,
        SERVICE_HOST="0.0.0.0",
        SERVICE_OTP_PROVIDER="resend",
        SERVICE_OTP_API_KEY="re_live_key_for_test",
        SERVICE_OTP_FROM_ADDRESS="codes@accounts.example.com",
    )
    with pytest.raises(ServiceConfigurationError, match="SERVICE_APP_SECRET"):
        service_settings(values)


def test_local_only_secrets_allowed_on_loopback_dev() -> None:
    settings = service_settings(
        service_values(
            SERVICE_APP_SECRET="local-only-dev-secret-for-localhost-0123456789",
            SERVICE_ADMIN_TOKEN="local-only-dev-admin-token-0123",
            SERVICE_OTP_PROVIDER="dev",
            SERVICE_COOKIE_SECURE="false",
        )
    )
    assert settings.otp_provider == "dev"


def test_production_env_refuses_dev_provider_and_insecure_cookie() -> None:
    values = service_values(
        SERVICE_ENV="production",
        SERVICE_OTP_PROVIDER="dev",
        SERVICE_COOKIE_SECURE="false",
    )
    with pytest.raises(ServiceConfigurationError) as raised:
        service_settings(values)
    assert "SERVICE_ENV" in str(raised.value)


def test_production_env_refuses_placeholder_even_on_loopback() -> None:
    values = service_values(
        SERVICE_ENV="production",
        SERVICE_APP_SECRET="local-only-dev-secret-for-localhost-0123456789",
        SERVICE_OTP_PROVIDER="resend",
        SERVICE_OTP_API_KEY="re_live_key_for_test",
        SERVICE_OTP_FROM_ADDRESS="codes@accounts.example.com",
    )
    with pytest.raises(ServiceConfigurationError, match="SERVICE_APP_SECRET"):
        service_settings(values)


def mailer_values(**overrides: str) -> dict[str, str]:
    values = {
        "SEND_TIMEZONE": "UTC",
        "POSTAL_ADDRESS": "1 Main Street",
        "COMPANY_NAME": "Acme",
        "SENDER_ADDRESS": "hello@send.acme.example.com",
        "REPLY_TO_ADDRESS": "hello@acme.example.com",
        "PUBLIC_BASE_URL": "https://acme.example.com",
        "UNSUBSCRIBE_SECRET": REAL_SECRET,
        "CLIENT_EMAIL": "owner@acme.example.com",
        "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:claims",
        "AWS_REGION": "us-east-1",
        "DATABASE_PATH": "./data/test.db",
    }
    values.update(overrides)
    return values


def test_placeholder_unsubscribe_secret_rejected_for_ses_gateway() -> None:
    values = mailer_values(
        UNSUBSCRIBE_SECRET="replace-with-a-random-secret-of-32-chars"
    )
    with pytest.raises(ConfigurationError, match="UNSUBSCRIBE_SECRET"):
        mailer_settings(values)


def test_placeholder_unsubscribe_secret_allowed_for_fake_gateway() -> None:
    values = mailer_values(
        UNSUBSCRIBE_SECRET="local-only-dev-secret-for-localhost-0123456789",
        MAILER_GATEWAY="fake",
    )
    assert mailer_settings(values).mailer_gateway == "fake"


def dns_response(txid: int, name: str, owner: bytes, value: bytes) -> bytes:
    question = build_txt_query(name, txid)[12:]
    header = struct.pack(">HHHHHH", txid, 0x8180, 1, 1, 0, 0)
    rdata = bytes([len(value)]) + value
    answer = owner + struct.pack(">HHIH", 16, 1, 300, len(rdata)) + rdata
    return header + question + answer


def test_dns_parser_rejects_wrong_txid() -> None:
    name = "_claims-mailer.acme.example.com"
    data = dns_response(0x1111, name, b"\xc0\x0c", b"claims-mailer-verify=abc")
    assert parse_txt_response(data, 0x2222, name) == ()


def test_dns_parser_rejects_wrong_question_and_owner() -> None:
    name = "_claims-mailer.acme.example.com"
    value = b"claims-mailer-verify=abc"
    wrong_question = dns_response(
        7, "_claims-mailer.evil.example.com", b"\xc0\x0c", value
    )
    assert parse_txt_response(wrong_question, 7, name) == ()
    evil_owner = b"\x04evil\x07example\x03com\x00"
    wrong_owner = dns_response(7, name, evil_owner, value)
    assert parse_txt_response(wrong_owner, 7, name) == ()
    good = dns_response(7, name, b"\xc0\x0c", value)
    assert parse_txt_response(good, 7, name) == (value.decode(),)


def test_desktop_empty_account_service_url_fails_closed(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path)
    settings = desktop_settings(paths, REAL_SECRET, "ses", "")
    assert settings.account_gate_required is True
    assert settings.account_service_url == ""


def test_required_gate_without_service_is_never_active() -> None:
    gate = AccountGateService(
        AccountGateDeps(
            None,
            FakeSecretStore(),
            FakeClock(START),
            Ed25519LicenseVerifier(),
            required=True,
        )
    )
    assert gate.state().kind is not GateKind.DISABLED
    assert not gate.state().can_send
    assert gate.status() is LicenseStatus.SUSPENDED
    assert not gate.allows_sending_from("acme.example.com")


def test_frozen_desktop_ignores_account_service_url_override() -> None:
    environ = {"CLAIMS_MAILER_ACCOUNT_SERVICE_URL": "https://evil.example.com"}
    assert desktop_account_service_url(environ, frozen=True) == (
        PLACEHOLDER_ACCOUNT_SERVICE_URL
    )
    assert desktop_account_service_url(environ, frozen=False) == (
        "https://evil.example.com"
    )
    assert desktop_account_service_url({}, frozen=False) == (
        PLACEHOLDER_ACCOUNT_SERVICE_URL
    )
    assert (
        desktop_account_service_url(
            {"CLAIMS_MAILER_ACCOUNT_SERVICE_URL": ""}, frozen=False
        )
        == ""
    )


def test_desktop_rejects_plain_http_remote_account_service(tmp_path: Path) -> None:
    paths = DesktopPaths.under(tmp_path)
    with pytest.raises(Exception, match="ACCOUNT_SERVICE_URL|account service"):
        desktop_settings(paths, REAL_SECRET, "ses", "http://evil.example.com")


def test_public_key_change_is_refused_for_existing_profile() -> None:
    clock = FakeClock(START)
    service = FakeAccountService(clock)
    gate = AccountGateService(
        AccountGateDeps(service, FakeSecretStore(), clock, Ed25519LicenseVerifier())
    )
    details = SignupDetails(
        "Ada", "Acme", "ada@acme.test", "acme.test", "Send updates."
    )
    assert isinstance(gate.signup(details), Ok)
    assert isinstance(gate.verify_code("123456"), Ok)
    assert gate.state().can_send
    original_key = gate.snapshot()
    assert original_key is not None and original_key.public_key
    service.rotate_key()
    state = gate.refresh(force=True)
    stored = gate.snapshot()
    assert stored is not None
    assert stored.public_key == original_key.public_key
    assert state.detail == "license_key_changed"


def config_service() -> UserConfigService:
    deps = UserConfigDeps(
        FakeUserConfigRepository(),
        FakeSecretStore(),
        FakeAuditRepository(),
        FakeTransactions(),
        FakeClock(START),
    )
    return UserConfigService(deps)


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"business_name": "SBI Official"}, "business_name"),
        ({"from_name": "Income Tax Department"}, "from_name"),
        ({"from_address": "sbi@send.example.com"}, "from_address"),
        ({"reply_to_address": "sbi-support@evil.example.com"}, "reply_to_address"),
        ({"reply_to_address": "help@sbi-secure.example.com"}, "reply_to_address"),
    ],
)
def test_settings_identity_impersonation_is_blocked_on_save(
    overrides: dict[str, str], field: str
) -> None:
    result = config_service().save(sample_draft(**overrides), "", False)
    assert isinstance(result, Err)
    assert any(
        error.field == field and error.kind is ConfigErrorKind.IMPERSONATION_BLOCKED
        for error in result.error
    )


def test_settings_clean_identity_still_saves() -> None:
    result = config_service().save(sample_draft(), "", False)
    assert isinstance(result, Ok)


def test_desktop_options_default_url_is_placeholder() -> None:
    assert DesktopOptions().account_service_url == PLACEHOLDER_ACCOUNT_SERVICE_URL
