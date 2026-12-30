import io
import urllib.request
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from tests.fakes.identity_helpers import error_code, seeded_account
from tests.fakes.service_env import (
    issue_activation_notice,
    make_service_env,
    sign_checklist,
)
from tests.fakes.system import FakeClock

from mailer.domain.errors import Err, ErrorClass, Ok, SendError
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from service.application import accounts as account_cases
from service.application import licensing, review
from service.application.identity_webhook import handle_didit_webhook
from service.application.review import DocumentUpload
from service.config import ServiceConfigurationError, settings_from_mapping
from service.domain.identity import IdentityNameMatch
from service.domain.identity_decision import name_match
from service.domain.records import AccountId, AccountStatus, DocumentKind
from service.infra.adapters import (
    HttpsOnlyRedirectHandler,
    NoRedirectHandler,
    fetch_json,
)
from service.infra.otp_mail import otp_subject
from service.web.admin_routes import make_admin_cookie, valid_admin_cookie

PENDING = AccountStatus.PENDING_REVIEW
HOURLY_OTP_LIMIT = 5
TRACKED_KEYS = 300
REJECTED_AUDIT_LIMIT = 20
APPROVED = AccountStatus.APPROVED


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class FakeOpener:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.requests: list[urllib.request.Request] = []

    def open(self, request: urllib.request.Request, timeout: float = 0) -> FakeResponse:
        self.requests.append(request)
        return FakeResponse(self.payload)


class FailingMailer:
    def deliver_otp(self, email: str, code: str) -> Err[SendError]:
        return Err(SendError(ErrorClass.TRANSIENT, "down", "down"))

    def dev_code(self, code: str) -> None:
        return None


def test_redirect_handlers_block_downgrade_and_all_live_redirects() -> None:
    request = urllib.request.Request("https://example.com/")
    https_only = HttpsOnlyRedirectHandler()
    assert (
        https_only.redirect_request(
            request, None, 302, "Found", {}, "http://169.254.169.254/"
        )
        is None
    )
    allowed = https_only.redirect_request(
        request, None, 302, "Found", {}, "https://rdap.example/domain/x"
    )
    assert allowed is not None
    assert (
        NoRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://example.com/next"
        )
        is None
    )


def test_fetch_json_caps_body_and_requires_https() -> None:
    opener = FakeOpener(b'{"events": []}')
    assert fetch_json("https://rdap.example/x", opener=opener) == {"events": []}
    assert fetch_json("http://rdap.example/x", opener=opener) is None
    big = FakeOpener(b'{"x": "' + b"a" * (300 * 1024) + b'"}')
    assert fetch_json("https://rdap.example/x", opener=big) is None


def test_otp_per_account_cooldown_and_hourly_cap(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps = replace(env.deps, config=replace(env.deps.config, otp_provider="resend"))
    assert isinstance(account_cases.send_otp(deps, account, env.clock.now()), Ok)
    second = account_cases.send_otp(deps, account, env.clock.now())
    assert error_code(second) == "rate_limited"
    for _ in range(4):
        env.clock.value += timedelta(seconds=61)
        assert isinstance(account_cases.send_otp(deps, account, env.clock.now()), Ok)
    env.clock.value += timedelta(seconds=61)
    sixth = account_cases.send_otp(deps, account, env.clock.now())
    assert error_code(sixth) == "rate_limited"
    assert len(env.mailer.sent) == HOURLY_OTP_LIMIT


def test_login_request_generic_on_delivery_failure(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    seeded_account(env, PENDING, "asha@asha-traders.example")
    deps = replace(
        env.deps,
        mailer=FailingMailer(),
        config=replace(env.deps.config, otp_provider="resend"),
    )
    known = account_cases.request_login_otp(
        deps, "asha@asha-traders.example", "1.2.3.4"
    )
    unknown = account_cases.request_login_otp(deps, "nobody@x.example", "1.2.3.4")
    assert isinstance(known, Ok) and known.value is None
    assert isinstance(unknown, Ok) and unknown.value is None


def test_login_verify_uniform_invalid_code(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    missing = account_cases.verify_login_otp(
        env.deps, "asha@asha-traders.example", "123456", "1.2.3.4"
    )
    assert error_code(missing) == "invalid_code"
    assert isinstance(account_cases.send_otp(env.deps, account, env.clock.now()), Ok)
    env.clock.value += timedelta(minutes=11)
    expired = account_cases.verify_login_otp(
        env.deps, "asha@asha-traders.example", "123456", "1.2.3.4"
    )
    assert error_code(expired) == "invalid_code"


def test_document_quota_per_kind_and_total_bytes(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    upload = DocumentUpload(
        DocumentKind.GOVERNMENT_ID, "id.txt", "text/plain", b"body text " * 10
    )
    for _ in range(3):
        assert isinstance(review.upload_document(env.deps, account, upload), Ok)
    fourth = review.upload_document(env.deps, account, upload)
    assert error_code(fourth) == "document_quota_exceeded"
    deps = replace(
        env.deps, config=replace(env.deps.config, max_document_total_bytes=350)
    )
    other = DocumentUpload(
        DocumentKind.BUSINESS_REGISTRATION, "reg.txt", "text/plain", b"body text " * 10
    )
    assert error_code(review.upload_document(deps, account, other)) == (
        "document_quota_exceeded"
    )


def test_name_match_requires_two_tokens_both_sides() -> None:
    assert name_match({"full_name": "Asha"}, "Asha Rao") is IdentityNameMatch.UNKNOWN
    assert name_match({"full_name": "Asha Rao"}, "Asha") is IdentityNameMatch.UNKNOWN
    assert name_match({"full_name": "Asha Rao"}, "Asha Rao") is IdentityNameMatch.MATCH
    assert name_match({"full_name": "Asha Rao"}, "Meera Rao") is (
        IdentityNameMatch.MISMATCH
    )


def test_authenticate_uniform_401(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    unknown = account_cases.authenticate_account(env.deps, AccountId(999999), "x")
    bad = account_cases.authenticate_account(env.deps, account.id, "wrong")
    assert error_code(unknown) == error_code(bad) == "bad_account_token"
    assert isinstance(unknown, Err) and isinstance(bad, Err)
    assert unknown.error.kind is bad.error.kind


def test_new_licence_revokes_prior(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, APPROVED, "asha@asha-traders.example")
    sign_checklist(env, int(account.id))
    issue_activation_notice(env, int(account.id))
    first = licensing.issue_for_account(env.deps, account)
    second = licensing.issue_for_account(env.deps, account)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.token != second.value.token
    assert error_code(licensing.verify_for_desktop(env.deps, first.value.token)) == (
        "license_revoked"
    )
    assert isinstance(licensing.verify_for_desktop(env.deps, second.value.token), Ok)


def test_rate_limiter_evicts_expired_keys(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    clock = FakeClock(env.clock.now())
    limiter = SingleProcessRateLimiter(clock)
    for index in range(300):
        assert limiter.allow(f"key:{index}", 1, 60)
    clock.value += timedelta(seconds=61)
    for index in range(300):
        assert limiter.allow(f"fresh:{index}", 1, 60)
    assert len(limiter._hits) <= TRACKED_KEYS


def test_production_requires_database_url() -> None:
    values = {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_ENV": "production",
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "fake-resend-key-for-tests",
        "SERVICE_OTP_FROM_ADDRESS": "codes@accounts.example.com",
        "SERVICE_HOST": "0.0.0.0",
    }
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DATABASE_URL"):
        settings_from_mapping(values)


def test_admin_cookie_bound_to_admin_token_hash(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    cookie = make_admin_cookie(env.deps)
    assert valid_admin_cookie(env.deps, cookie)
    rotated = replace(
        env.deps,
        config=replace(env.deps.config, admin_token_hash="0" * 64),
    )
    assert not valid_admin_cookie(rotated, cookie)


def test_otp_subject_has_no_code() -> None:
    assert "123456" not in otp_subject("Claims Mailer")


def test_webhook_rejected_audit_is_bounded(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    deps = replace(
        env.deps,
        config=replace(env.deps.config, didit_webhook_secret="aaaaaaaaaaaa"),
    )
    for _ in range(40):
        result = handle_didit_webhook(deps, b"{}", {})
        assert isinstance(result, Err)
    events = deps.audit.list_recent(100)
    rejected = [e for e in events if e.action == "didit_webhook_rejected"]
    assert 0 < len(rejected) <= REJECTED_AUDIT_LIMIT
