import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.fakes.account_service import FakeAccountService, sample_profile
from tests.fakes.identity_helpers import (
    decided_session,
    enabled_deps,
    grey_account,
    must_account,
    seeded_account,
    started_session_id,
)
from tests.fakes.service_env import make_service_env
from tests.fakes.system import FakeClock
from tests.fakes.user_config import FakeSecretStore

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.domain.account import (
    AccountServiceError,
    AccountServiceErrorKind,
    AccountStatus,
    GateKind,
    SignupDetails,
    VerificationOutcome,
)
from mailer.domain.errors import Err, Ok
from mailer.infra.system.account_service import HttpAccountService
from mailer.infra.system.license_token import Ed25519LicenseVerifier
from service.application import identity
from service.domain.identity import IdentityDecision
from service.domain.records import AccountStatus as ServiceStatus

START = datetime(2026, 12, 24, 12, tzinfo=UTC)
DETAILS = SignupDetails(
    "Ada Owner",
    "Acme Claims",
    "ada@acme.test",
    "acme.test",
    "Send claim updates to our customers.",
)
START_URL = "https://verify.didit.me/session/test-session"


@dataclass
class RecordedRequest:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes


@dataclass
class StubTransport:
    responses: list[tuple[int, bytes]] = field(default_factory=list)
    requests: list[RecordedRequest] = field(default_factory=list)

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        self.requests.append(RecordedRequest(method, url, headers, body))
        return self.responses.pop(0)


def http_service(
    responses: list[tuple[int, object]],
) -> tuple[HttpAccountService, StubTransport]:
    transport = StubTransport(
        responses=[(status, json.dumps(body).encode()) for status, body in responses]
    )
    return HttpAccountService("https://accounts.example.test", transport), transport


def test_http_start_identity_check_posts_and_parses_launch_url() -> None:
    service, transport = http_service(
        [(200, {"status": "verification_in_progress", "start_url": START_URL})]
    )
    result = service.start_identity_check(7, "account-test-token")
    assert isinstance(result, Ok)
    assert result.value.start_url == START_URL
    request = transport.requests[0]
    assert request.method == "POST"
    assert request.url == "https://accounts.example.test/accounts/7/identity-check"
    assert request.headers["Authorization"] == "Bearer account-test-token"
    assert json.loads(request.body) == {}


@pytest.mark.parametrize(
    "start_url",
    [
        "http://verify.didit.me/session/test-session",
        "https://didit.me.example.test/session/test-session",
        "https://verify.didit.me@evil.example.test/session/test-session",
        "https://verify.didit.me:8443/session/test-session",
        "javascript:alert(1)",
        "",
    ],
)
def test_http_start_identity_check_rejects_untrusted_launch_url(
    start_url: str,
) -> None:
    service, _transport = http_service(
        [(200, {"status": "verification_in_progress", "start_url": start_url})]
    )
    result = service.start_identity_check(7, "account-test-token")
    assert isinstance(result, Err)
    assert result.error.code == "bad_response"


def test_http_verification_progress_parses_generic_next_steps() -> None:
    service, transport = http_service(
        [
            (
                200,
                {
                    "status": "verification_in_progress",
                    "identity_check_available": True,
                    "documents_required": False,
                },
            )
        ]
    )
    result = service.verification_progress(7, "account-test-token")
    assert isinstance(result, Ok)
    assert result.value.outcome is VerificationOutcome.IN_PROGRESS
    assert result.value.identity_check_available
    assert not result.value.documents_required
    request = transport.requests[0]
    assert request.method == "GET"
    assert request.url == "https://accounts.example.test/accounts/7/verification"


def test_http_verification_progress_rejects_unknown_status() -> None:
    service, _transport = http_service([(200, {"status": "human_review"})])
    result = service.verification_progress(7, "account-test-token")
    assert isinstance(result, Err)
    assert result.error.code == "bad_response"


@dataclass
class GateEnv:
    clock: FakeClock
    service: FakeAccountService
    gate: AccountGateService


def make_gate_env() -> GateEnv:
    clock = FakeClock(START)
    service = FakeAccountService(clock)
    gate = AccountGateService(
        AccountGateDeps(service, FakeSecretStore(), clock, Ed25519LicenseVerifier())
    )
    return GateEnv(clock, service, gate)


def pending_identity(env: GateEnv) -> None:
    env.service.evaluation_status = AccountStatus.VERIFICATION_PENDING
    env.service.identity_check_available = True
    env.service.documents_required = False
    assert isinstance(env.gate.signup(DETAILS), Ok)
    result = env.gate.verify_code("123456")
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.PENDING_REVIEW


def test_gate_records_identity_next_step_after_evaluation() -> None:
    env = make_gate_env()
    pending_identity(env)
    snapshot = env.gate.snapshot()
    assert snapshot is not None
    assert snapshot.identity_check_available
    assert not snapshot.documents_required
    assert not env.gate.state().can_send


def test_gate_start_identity_check_returns_url_and_marks_pending() -> None:
    env = make_gate_env()
    pending_identity(env)
    result = env.gate.start_identity_check()
    assert isinstance(result, Ok)
    assert result.value.start_url == START_URL
    snapshot = env.gate.snapshot()
    assert snapshot is not None
    assert not snapshot.identity_check_available
    assert "start_identity_check" in env.service.calls


def test_gate_generic_start_refusal_refreshes_to_wait_state() -> None:
    env = make_gate_env()
    pending_identity(env)
    env.service.identity_start_error = AccountServiceError(
        AccountServiceErrorKind.CONFLICT,
        "verification_in_progress",
        "Verification is in progress.",
    )
    env.service.identity_check_available = False
    result = env.gate.start_identity_check()
    assert isinstance(result, Err)
    assert result.error.code == "verification_in_progress"
    snapshot = env.gate.snapshot()
    assert snapshot is not None
    assert not snapshot.identity_check_available
    assert not snapshot.documents_required


def test_gate_poll_activates_licence_once_verified() -> None:
    env = make_gate_env()
    pending_identity(env)
    assert isinstance(env.gate.start_identity_check(), Ok)
    env.service.profile = sample_profile(
        status=AccountStatus.APPROVED, email_verified=True, domain_verified=True
    )
    result = env.gate.check_verification()
    assert isinstance(result, Ok)
    assert result.value.kind is GateKind.ACTIVE
    snapshot = env.gate.snapshot()
    assert snapshot is not None
    assert not snapshot.identity_check_available
    assert not snapshot.documents_required


def test_gate_start_without_account_is_refused() -> None:
    env = make_gate_env()
    result = env.gate.start_identity_check()
    assert isinstance(result, Err)
    assert result.error.code == "not_signed_in"


def test_service_progress_offers_identity_for_pending_account(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, ServiceStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    progress = identity.public_verification_progress(deps, account)
    assert progress.status == "verification_in_progress"
    assert progress.identity_check_available
    assert not progress.documents_required


def test_service_progress_offers_identity_and_documents_for_grey(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, _fake = enabled_deps(env)
    progress = identity.public_verification_progress(deps, account)
    assert progress.identity_check_available
    assert progress.documents_required


def test_service_progress_waits_while_session_is_pending(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, ServiceStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    started_session_id(deps, account)
    progress = identity.public_verification_progress(
        deps, must_account(deps, account.id)
    )
    assert progress.status == "verification_in_progress"
    assert not progress.identity_check_available
    assert not progress.documents_required


@pytest.mark.parametrize(
    "status", [ServiceStatus.HUMAN_REVIEW, ServiceStatus.PERMANENTLY_BANNED]
)
def test_service_progress_hides_hidden_states_behind_generic_wait(
    tmp_path: Path, status: ServiceStatus
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, status, "asha@asha-traders.example")
    deps, _fake = enabled_deps(env)
    progress = identity.public_verification_progress(deps, account)
    assert progress.status == "verification_in_progress"
    assert not progress.identity_check_available
    assert not progress.documents_required
    assert status.value not in str(progress)


def test_service_progress_grey_pass_leaves_documents_only(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    progress = identity.public_verification_progress(
        deps, must_account(deps, account.id)
    )
    assert not progress.identity_check_available
    assert progress.documents_required


def test_service_progress_without_identity_flag_keeps_documents_fallback(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    progress = identity.public_verification_progress(env.deps, account)
    assert not progress.identity_check_available
    assert progress.documents_required
