import base64
import json
from dataclasses import dataclass, field

from mailer.domain.account import (
    AccountServiceErrorKind,
    AccountStatus,
    SignupDetails,
)
from mailer.domain.errors import Err, Ok
from mailer.infra.system.account_service import (
    MAX_ATTEMPTS,
    TIMEOUT_SECONDS,
    HttpAccountService,
)

ACCOUNT_ID = 7
MIN_COLD_START_TIMEOUT = 30
ACCOUNT_JSON = {
    "account_id": 7,
    "name": "Ada Owner",
    "business_name": "Acme Claims",
    "business_email": "ada@acme.test",
    "sending_domain": "acme.test",
    "status": "pending_email",
    "email_verified": False,
    "domain_verified": False,
    "risk_score": None,
    "decision_reason": "",
    "account_token": "account-test-token-1234567890",
    "domain_proof": {
        "txt_name": "_claims-mailer.acme.test",
        "txt_value": "claims-mailer-verify=proof",
    },
}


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
    fail: bool = False

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        self.requests.append(RecordedRequest(method, url, headers, body))
        if self.fail:
            raise OSError("connection refused")
        return self.responses.pop(0)


def service_with(
    responses: list[tuple[int, object]],
) -> tuple[HttpAccountService, StubTransport]:
    transport = StubTransport(
        responses=[(status, json.dumps(body).encode()) for status, body in responses]
    )
    return HttpAccountService("https://accounts.example.test/", transport), transport


def test_signup_posts_to_accounts_and_parses_grant() -> None:
    service, transport = service_with([(201, ACCOUNT_JSON)])
    result = service.signup(
        SignupDetails("Ada", "Acme", "ada@acme.test", "acme.test", "Updates")
    )
    assert isinstance(result, Ok)
    assert result.value.profile.account_id == ACCOUNT_ID
    assert result.value.profile.status is AccountStatus.PENDING_EMAIL
    assert result.value.proof is not None
    assert result.value.proof.txt_name == "_claims-mailer.acme.test"
    request = transport.requests[0]
    assert request.method == "POST"
    assert request.url == "https://accounts.example.test/accounts"
    assert json.loads(request.body)["sending_domain"] == "acme.test"


def test_authorized_calls_send_bearer_token() -> None:
    service, transport = service_with([(200, ACCOUNT_JSON)])
    result = service.fetch_account(7, "account-token-1234567890")
    assert isinstance(result, Ok)
    request = transport.requests[0]
    assert request.url == "https://accounts.example.test/accounts/7"
    assert request.headers["Authorization"] == "Bearer account-token-1234567890"


def test_license_and_public_key_parsing() -> None:
    service, transport = service_with(
        [
            (
                200,
                {
                    "license_token": "aaa.bbb.ccc",
                    "expires_at": "2026-12-18T12:00:00+00:00",
                },
            ),
            (
                200,
                {
                    "algorithm": "EdDSA",
                    "public_key": base64.urlsafe_b64encode(bytes(range(32)))
                    .decode()
                    .rstrip("="),
                },
            ),
        ]
    )
    license_result = service.issue_license(7, "account-token-1234567890")
    assert isinstance(license_result, Ok)
    assert license_result.value.token == "aaa.bbb.ccc"
    assert license_result.value.expires_at is not None
    key_result = service.public_key()
    assert isinstance(key_result, Ok)
    assert key_result.value == bytes(range(32))
    assert transport.requests[1].url.endswith("/license/public-key")


def test_service_error_body_maps_to_typed_error() -> None:
    service, _transport = service_with(
        [(403, {"error": "license_revoked", "message": "License revoked."})]
    )
    result = service.refresh_license(7, "account-token-1234567890", "aaa.bbb.ccc")
    assert isinstance(result, Err)
    assert result.error.kind is AccountServiceErrorKind.FORBIDDEN
    assert result.error.code == "license_revoked"


def test_unreachable_service_maps_to_unreachable() -> None:
    transport = StubTransport(fail=True)
    service = HttpAccountService("https://accounts.example.test", transport)
    result = service.public_key()
    assert isinstance(result, Err)
    assert result.error.kind is AccountServiceErrorKind.UNREACHABLE


def test_malformed_response_maps_to_bad_response() -> None:
    transport = StubTransport(responses=[(200, b"not json")])
    service = HttpAccountService("https://accounts.example.test", transport)
    result = service.public_key()
    assert isinstance(result, Err)
    assert result.error.kind is AccountServiceErrorKind.BAD_RESPONSE


def test_verify_login_code_posts_email_and_code() -> None:
    service, transport = service_with([(200, ACCOUNT_JSON)])
    result = service.verify_login_code("ada@acme.test", "123456")
    assert isinstance(result, Ok)
    request = transport.requests[0]
    assert request.url == "https://accounts.example.test/accounts/login/verify"
    assert json.loads(request.body) == {"email": "ada@acme.test", "code": "123456"}


def test_unreachable_service_is_retried_for_cold_start() -> None:
    calls = {"count": 0}

    def flaky(
        method: str, url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        calls["count"] += 1
        if calls["count"] < MAX_ATTEMPTS:
            raise OSError("waking up")
        return 200, json.dumps(ACCOUNT_JSON).encode()

    service = HttpAccountService("https://accounts.example.test", flaky)
    result = service.fetch_account(7, "account-token-1234567890")
    assert isinstance(result, Ok)
    assert calls["count"] == MAX_ATTEMPTS
    assert TIMEOUT_SECONDS >= MIN_COLD_START_TIMEOUT
