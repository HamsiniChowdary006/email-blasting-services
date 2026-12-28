from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from tests.fakes.account_service import FakeAccountService, sample_profile
from tests.fakes.repositories import FakeAuditRepository
from tests.fakes.system import FakeClock
from tests.fakes.user_config import FakeSecretStore

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.domain.account import (
    ACCOUNT_PROFILE_SECRET_NAME,
    ACCOUNT_TOKEN_SECRET_NAME,
    LICENSE_TOKEN_SECRET_NAME,
    AccountStatus,
    GateKind,
    GateState,
    SignupDetails,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.ports import LicenseStatus
from mailer.domain.user_config import SecretValue
from mailer.infra.system.license_token import Ed25519LicenseVerifier
from mailer.web.messages_setup import check_result_page

START = datetime(2026, 12, 16, 12, tzinfo=UTC)
DETAILS = SignupDetails(
    "Ada Owner",
    "Acme Claims",
    "ada@acme.test",
    "acme.test",
    "Send claim updates to our customers.",
)


@dataclass
class GateEnv:
    clock: FakeClock
    service: FakeAccountService
    secrets: FakeSecretStore
    gate: AccountGateService
    audit: FakeAuditRepository


def make_env() -> GateEnv:
    clock = FakeClock(START)
    service = FakeAccountService(clock)
    secrets = FakeSecretStore()
    audit = FakeAuditRepository()
    gate = AccountGateService(
        AccountGateDeps(service, secrets, clock, Ed25519LicenseVerifier(), audit)
    )
    return GateEnv(clock, service, secrets, gate, audit)


def signed_up(env: GateEnv) -> None:
    result = env.gate.signup(DETAILS)
    assert isinstance(result, Ok)


def approved(env: GateEnv) -> None:
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.ACTIVE


def test_signup_stores_account_in_secret_store_and_blocks_sending() -> None:
    env = make_env()
    signed_up(env)
    state = env.gate.state()
    assert state.kind is GateKind.PENDING_EMAIL
    assert not state.can_send
    assert env.gate.status() is LicenseStatus.SUSPENDED
    stored = env.secrets.get(ACCOUNT_TOKEN_SECRET_NAME)
    assert stored is not None
    assert "faketoken" in stored.value


def test_verify_code_approves_and_activates_48_hour_license() -> None:
    env = make_env()
    approved(env)
    state = env.gate.state()
    assert state.can_send
    assert state.expires_at == START + timedelta(hours=48)
    assert env.gate.status() is LicenseStatus.ACTIVE
    assert env.gate.allows_sending_from("acme.test")
    assert env.gate.allows_sending_from("send.acme.test")
    assert not env.gate.allows_sending_from("example.com")
    assert not env.gate.allows_sending_from("other.test")


def test_wrong_code_does_not_activate() -> None:
    env = make_env()
    signed_up(env)
    result = env.gate.verify_code("000000")
    assert isinstance(result, Err)
    assert result.error.code == "invalid_code"
    assert env.gate.state().kind is GateKind.PENDING_EMAIL


def test_offline_grace_ends_exactly_at_token_expiry() -> None:
    env = make_env()
    approved(env)
    env.service.unreachable = True
    env.clock.value = START + timedelta(hours=47, minutes=59, seconds=59)
    assert env.gate.state().kind is GateKind.ACTIVE
    assert env.gate.status() is LicenseStatus.ACTIVE
    env.clock.value = START + timedelta(hours=48)
    assert env.gate.state().kind is GateKind.EXPIRED
    assert env.gate.status() is LicenseStatus.SUSPENDED


def test_refresh_online_extends_license_before_expiry() -> None:
    env = make_env()
    approved(env)
    env.clock.value = START + timedelta(hours=40)
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.ACTIVE
    assert state.expires_at == START + timedelta(hours=88)


def test_refresh_unreachable_keeps_existing_token_until_expiry() -> None:
    env = make_env()
    approved(env)
    env.service.unreachable = True
    env.clock.value = START + timedelta(hours=40)
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.ACTIVE
    assert state.expires_at == START + timedelta(hours=48)
    assert state.detail == "unreachable"


def test_refresh_after_expiry_reissues_when_account_approved() -> None:
    env = make_env()
    approved(env)
    env.clock.value = START + timedelta(hours=49)
    assert env.gate.state().kind is GateKind.EXPIRED
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.ACTIVE
    assert state.expires_at == START + timedelta(hours=97)


def test_revoked_license_blocks_sending_at_refresh() -> None:
    env = make_env()
    approved(env)
    env.service.license_revoked = True
    env.clock.value = START + timedelta(hours=1)
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.REVOKED
    assert not state.can_send
    assert env.gate.state().kind is GateKind.REVOKED


def test_suspended_account_blocks_sending_at_refresh() -> None:
    env = make_env()
    approved(env)
    env.service.profile = sample_profile(
        status=AccountStatus.SUSPENDED, email_verified=True, domain_verified=True
    )
    env.clock.value = START + timedelta(hours=1)
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.SUSPENDED
    assert env.gate.status() is LicenseStatus.SUSPENDED


def test_grey_zone_pending_review_has_no_license() -> None:
    env = make_env()
    env.service.evaluation_status = AccountStatus.PENDING_REVIEW
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.PENDING_REVIEW
    assert not result.value.can_send
    assert "issue_license" not in env.service.calls


def test_pending_review_approval_activates_on_check() -> None:
    env = make_env()
    env.service.evaluation_status = AccountStatus.PENDING_REVIEW
    signed_up(env)
    env.gate.verify_code("123456")
    env.service.profile = sample_profile(
        status=AccountStatus.APPROVED, email_verified=True, domain_verified=True
    )
    state = env.gate.check_verification()
    assert isinstance(state, Ok)
    assert state.value.kind is GateKind.ACTIVE


def test_rejected_account_has_no_license() -> None:
    env = make_env()
    env.service.evaluation_status = AccountStatus.REJECTED
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.REJECTED
    assert not result.value.can_send


def test_domain_proof_missing_keeps_pending_state_with_proof() -> None:
    env = make_env()
    env.service.domain_proof_ready = False
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.PENDING_EMAIL
    assert result.value.detail == "domain_proof_missing"
    snapshot = env.gate.snapshot()
    assert snapshot is not None
    assert snapshot.proof is not None
    assert snapshot.proof.txt_name == "_claims-mailer.acme.test"


def test_token_longer_than_48_hours_is_rejected() -> None:
    env = make_env()
    env.service.license_lifetime = timedelta(hours=49)
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.NO_LICENSE
    assert result.value.detail == "license_lifetime_out_of_range"
    assert not result.value.can_send


def test_token_for_other_domain_is_rejected() -> None:
    env = make_env()
    env.service.license_domain = "other.test"
    signed_up(env)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.NO_LICENSE
    assert result.value.detail == "wrong_domain"


def test_tampered_stored_token_is_invalid() -> None:
    env = make_env()
    approved(env)
    stored = env.secrets.get(LICENSE_TOKEN_SECRET_NAME)
    assert stored is not None
    from mailer.domain.user_config import SecretValue

    head, payload, signature = stored.value.split(".")
    flipped = "A" if signature[0] != "A" else "B"
    env.secrets.set(
        LICENSE_TOKEN_SECRET_NAME,
        SecretValue(f"{head}.{payload}.{flipped}{signature[1:]}"),
    )
    assert env.gate.state().kind is GateKind.INVALID


def test_login_code_uses_stored_account_id() -> None:
    env = make_env()
    approved(env)
    env.clock.value = START + timedelta(hours=49)
    result = env.gate.request_login_code("ada@acme.test")
    assert isinstance(result, Ok)
    verified = env.gate.verify_code("123456")
    assert isinstance(verified, Ok)
    assert verified.value.kind is GateKind.ACTIVE


def test_login_with_email_and_code_on_fresh_install() -> None:
    env = make_env()
    env.service.profile = sample_profile(
        status=AccountStatus.APPROVED, email_verified=True, domain_verified=True
    )
    result = env.gate.request_login_code("ada@acme.test")
    assert isinstance(result, Ok)
    verified = env.gate.verify_code("123456")
    assert isinstance(verified, Ok)
    assert verified.value.kind is GateKind.ACTIVE
    assert "verify_login_code:ada@acme.test" in env.service.calls


def test_status_refresh_is_throttled_to_15_minutes() -> None:
    env = make_env()
    approved(env)
    env.service.calls.clear()
    env.gate.status()
    env.clock.value = START + timedelta(minutes=14, seconds=59)
    env.gate.status()
    assert env.service.calls == []
    env.clock.value = START + timedelta(minutes=15)
    env.gate.status()
    assert "fetch_account" in env.service.calls


def test_disabled_gate_allows_legacy_sending() -> None:
    clock = FakeClock(START)
    gate = AccountGateService(
        AccountGateDeps(None, FakeSecretStore(), clock, Ed25519LicenseVerifier())
    )
    assert gate.state().kind is GateKind.DISABLED
    assert gate.status() is LicenseStatus.ACTIVE
    assert gate.allows_sending_from("example.com")
    assert not gate.enabled


def test_sign_out_account_clears_stored_license() -> None:
    env = make_env()
    approved(env)
    env.gate.sign_out_account()
    assert env.gate.state().kind is GateKind.NOT_SIGNED_IN
    assert env.secrets.get(LICENSE_TOKEN_SECRET_NAME) is None
    assert env.secrets.get(ACCOUNT_PROFILE_SECRET_NAME) is None


def test_rotated_signing_key_recovers_after_authenticated_issue() -> None:
    env = make_env()
    approved(env)
    before = env.gate.snapshot()
    assert before is not None and before.public_key
    env.service.rotate_key()
    env.clock.value = START + timedelta(hours=1)
    state = env.gate.refresh(force=True)
    stored = env.gate.snapshot()
    assert state.kind is GateKind.ACTIVE
    assert stored is not None
    assert stored.public_key == env.service.public_key_bytes()
    assert stored.public_key != before.public_key
    assert any(
        entry.action == "license_key_changed_accepted" for entry in env.audit.entries
    )


def test_rotated_signing_key_is_not_accepted_without_account_token() -> None:
    env = make_env()
    approved(env)
    before = env.gate.snapshot()
    assert before is not None and before.public_key
    env.service.rotate_key()
    env.secrets.set(ACCOUNT_TOKEN_SECRET_NAME, SecretValue("forged token value"))
    env.clock.value = START + timedelta(hours=49)
    state = env.gate.refresh(force=True)
    stored = env.gate.snapshot()
    assert not state.can_send
    assert stored is not None
    assert stored.public_key == before.public_key


def test_licence_issued_ahead_of_desktop_clock_within_skew_activates() -> None:
    env = make_env()
    approved(env)
    env.clock.value = START + timedelta(hours=1)
    env.service.clock = FakeClock(START + timedelta(hours=1, minutes=2))
    state = env.gate.refresh(force=True)
    assert state.kind is GateKind.ACTIVE


def test_check_result_names_clock_skew_failure() -> None:
    profile = sample_profile(
        status=AccountStatus.APPROVED, email_verified=True, domain_verified=True
    )
    state = GateState(GateKind.NO_LICENSE, profile, detail="license_not_yet_valid")
    error, notice = check_result_page(state)
    assert "clock" in error.lower()
    assert "license_not_yet_valid" in error
    assert notice == ""


def test_check_result_names_signature_failure() -> None:
    profile = sample_profile(
        status=AccountStatus.APPROVED, email_verified=True, domain_verified=True
    )
    state = GateState(GateKind.NO_LICENSE, profile, detail="bad_signature")
    error, notice = check_result_page(state)
    assert "signature" in error.lower()
    assert "bad_signature" in error
    assert notice == ""
