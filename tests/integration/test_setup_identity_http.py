import json
from dataclasses import replace
from pathlib import Path

from tests.fakes.http_client import HttpClient, RunningServer, csrf_token
from tests.fakes.web_env import WebEnvOptions, make_web_env

from mailer.domain.account import (
    AccountServiceError,
    AccountServiceErrorKind,
    AccountStatus,
)

HTTP_OK = 200
HTTP_FORBIDDEN = 403
START_URL = "https://verify.didit.me/session/test-session"
HIDDEN_WORDS = ("human review", "permanently banned", "attempt", "risk score")


def signup_form(token: str) -> dict[str, str]:
    return {
        "csrf_token": token,
        "name": "Ada Owner",
        "business_name": "Acme Claims",
        "business_email": "ada@acme.test",
        "sending_domain": "acme.test",
        "intended_use": "Send claim updates to our customers.",
        "terms_accepted": "yes",
    }


def verified_setup_body(client: HttpClient) -> str:
    setup = client.request("GET", "/setup")
    signed_up = client.request(
        "POST", "/setup/signup", signup_form(csrf_token(setup.body))
    )
    verified = client.request(
        "POST",
        "/setup/verify",
        {"csrf_token": csrf_token(signed_up.body), "code": "123456"},
    )
    assert verified.status == HTTP_OK
    return verified.body


def test_identity_card_launches_check_and_polls_for_result(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.evaluation_status = AccountStatus.VERIFICATION_PENDING
    env.account_service.identity_check_available = True
    env.account_service.documents_required = False
    with RunningServer(env.app) as client:
        body = verified_setup_body(client)
        assert "Verification in progress" in body
        assert "Verify your identity" in body
        assert "Start identity check" in body
        assert "Documents we need from you" not in body
        assert "data-verification-poll" in body
        for word in HIDDEN_WORDS:
            assert word not in body.lower()

        no_csrf = client.request("POST", "/setup/identity-check", {})
        assert no_csrf.status == HTTP_FORBIDDEN

        started = client.request(
            "POST",
            "/setup/identity-check",
            {"csrf_token": csrf_token(body)},
        )
        assert started.status == HTTP_OK
        assert "Open identity check" in started.body
        assert f'href="{START_URL}"' in started.body
        assert 'target="_blank"' in started.body
        assert 'rel="noopener noreferrer"' in started.body
        assert "keep this tab open" in started.body.lower()
        assert "Start identity check" not in started.body
        assert "start_identity_check" in env.account_service.calls

        polled = client.request(
            "POST",
            "/setup/verification-status",
            {"csrf_token": csrf_token(started.body)},
        )
        assert polled.status == HTTP_OK
        payload = json.loads(polled.body)
        assert payload["state"] == "pending_review"
        assert payload["signature"]

        env.account_service.profile = replace(
            env.account_service.profile,
            status=AccountStatus.APPROVED,
            email_verified=True,
            domain_verified=True,
        )
        approved_poll = client.request(
            "POST",
            "/setup/verification-status",
            {"csrf_token": csrf_token(started.body)},
        )
        approved_payload = json.loads(approved_poll.body)
        assert approved_payload["state"] == "active"
        assert approved_payload["signature"] != payload["signature"]

        setup = client.request("GET", "/setup")
        assert "approved and licensed" in setup.body
    env.database.close()


def test_generic_wait_shows_no_identity_or_document_step(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.evaluation_status = AccountStatus.PENDING_REVIEW
    env.account_service.identity_check_available = False
    env.account_service.documents_required = False
    with RunningServer(env.app) as client:
        body = verified_setup_body(client)
        assert "Verification in progress" in body
        assert "nothing you need to do right now" in body
        assert "Start identity check" not in body
        assert "Documents we need from you" not in body
        assert "data-verification-poll" in body
        for word in HIDDEN_WORDS:
            assert word not in body.lower()
    env.database.close()


def test_generic_start_refusal_is_not_shown_as_an_error(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.evaluation_status = AccountStatus.VERIFICATION_PENDING
    env.account_service.identity_check_available = True
    env.account_service.documents_required = False
    env.account_service.identity_start_error = AccountServiceError(
        AccountServiceErrorKind.CONFLICT,
        "verification_in_progress",
        "Verification is in progress.",
    )
    with RunningServer(env.app) as client:
        body = verified_setup_body(client)
        env.account_service.identity_check_available = False
        started = client.request(
            "POST",
            "/setup/identity-check",
            {"csrf_token": csrf_token(body)},
        )
        assert started.status == HTTP_OK
        assert "Verification in progress" in started.body
        assert "nothing you need to do right now" in started.body
        assert 'role="alert"' not in started.body
        for word in HIDDEN_WORDS:
            assert word not in started.body.lower()
    env.database.close()


def test_identity_check_is_primary_before_document_fallback(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.evaluation_status = AccountStatus.PENDING_REVIEW
    env.account_service.identity_check_available = True
    env.account_service.documents_required = True
    with RunningServer(env.app) as client:
        body = verified_setup_body(client)
        assert "Verify your identity" in body
        assert "Documents we need from you" not in body
        assert "Didit" in body
        assert "a person reviews" not in body
    env.database.close()
