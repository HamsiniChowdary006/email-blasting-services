from dataclasses import replace
from datetime import UTC, datetime, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tests.fakes.account_service import ACCOUNT_TOKEN, FakeAccountService
from tests.fakes.system import FakeClock

from mailer.domain.account import AccountStatus
from mailer.domain.errors import Err, Ok
from mailer.infra.system.license_token import Ed25519LicenseVerifier

ACCOUNT_ID = 7
START = datetime(2026, 12, 16, 12, tzinfo=UTC)


def issued_token() -> tuple[FakeAccountService, str]:
    clock = FakeClock(START)
    service = FakeAccountService(clock)
    service.profile = replace(
        service.profile,
        status=AccountStatus.APPROVED,
        email_verified=True,
        domain_verified=True,
    )
    grant = service.issue_license(7, ACCOUNT_TOKEN)
    assert isinstance(grant, Ok)
    return service, grant.value.token


def test_verifies_ed25519_token_offline() -> None:
    service, token = issued_token()
    result = Ed25519LicenseVerifier().verify(
        service.public_key_bytes(), token, START + timedelta(hours=47)
    )
    assert isinstance(result, Ok)
    assert result.value.account_id == ACCOUNT_ID
    assert result.value.sending_domain == "acme.test"
    assert result.value.expires_at == START + timedelta(hours=48)


def test_expired_token_is_rejected_at_boundary() -> None:
    service, token = issued_token()
    result = Ed25519LicenseVerifier().verify(
        service.public_key_bytes(), token, START + timedelta(hours=48)
    )
    assert isinstance(result, Err)
    assert result.error == "license_expired"


def test_tampered_signature_is_rejected() -> None:
    service, token = issued_token()
    head, payload, signature = token.split(".")
    flipped = "A" if signature[0] != "A" else "B"
    tampered = f"{head}.{payload}.{flipped}{signature[1:]}"
    result = Ed25519LicenseVerifier().verify(
        service.public_key_bytes(), tampered, START
    )
    assert isinstance(result, Err)
    assert result.error == "bad_signature"


def test_malformed_token_is_rejected() -> None:
    service, _token = issued_token()
    result = Ed25519LicenseVerifier().verify(
        service.public_key_bytes(), "not-a-token", START
    )
    assert isinstance(result, Err)
    assert result.error == "malformed_token"


def test_wrong_public_key_is_rejected() -> None:
    _service, token = issued_token()
    other = FakeAccountService(FakeClock(START))
    other.key = Ed25519PrivateKey.from_private_bytes(bytes(range(32, 64)))
    result = Ed25519LicenseVerifier().verify(other.public_key_bytes(), token, START)
    assert isinstance(result, Err)
    assert result.error == "bad_signature"
