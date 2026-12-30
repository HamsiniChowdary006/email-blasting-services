import hashlib
import hmac
import json
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest
from tests.fakes.http_client import RunningServer
from tests.fakes.identity_helpers import (
    GENERIC_WAIT,
    audit_actions,
    enabled_deps,
    must_account,
    seeded_account,
    started_session_id,
)
from tests.fakes.service_env import (
    START,
    JsonClient,
    bearer,
    make_service_env,
)

from mailer.domain.errors import Err, Ok
from service.application import identity
from service.application.types import ServiceDeps
from service.config import ServiceConfigurationError, settings_from_mapping
from service.domain.identity import (
    IdentityCheckRequest,
    IdentityDecision,
    IdentityDocumentType,
    IdentityNameMatch,
)
from service.domain.records import AccountId, AccountStatus
from service.infra.didit import DiditIdentityProvider, DiditSettings
from service.web.app import create_app

FAKE_WEBHOOK_SECRET = "fake webhook secret"
FAKE_API_KEY = "fake api key phrase"
HTTP_OK = 200
HTTP_UNAUTHORIZED = 401
HTTP_UNAVAILABLE = 503
RETENTION_DAYS = 45


def canonical(payload: dict[str, object]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def signed_headers(
    payload: dict[str, object], secret: str = FAKE_WEBHOOK_SECRET
) -> dict[str, str]:
    digest = hmac.new(secret.encode(), canonical(payload), hashlib.sha256)
    signature = digest.hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Signature-V2": signature,
        "X-Timestamp": str(int(START.timestamp())),
    }


def webhook_payload(
    session_id: str, status: str, event_id: str = "fake-event-1"
) -> dict[str, object]:
    return {
        "event_id": event_id,
        "session_id": session_id,
        "status": status,
        "webhook_type": "status.updated",
        "timestamp": int(START.timestamp()),
        "decision": {
            "id_verifications": [
                {
                    "document_type": "passport",
                    "document_number": "FAKE12345",
                    "issuing_state": "IN",
                    "first_name": "Asha",
                    "last_name": "Rao",
                    "warnings": [],
                }
            ],
            "liveness_checks": [],
            "face_matches": [],
        },
    }


def webhook_deps(env_deps: ServiceDeps) -> ServiceDeps:
    config = replace(env_deps.config, didit_webhook_secret=FAKE_WEBHOOK_SECRET)
    return replace(env_deps, config=config)


def test_signed_webhook_pass_pends_for_checklist_and_replay_is_ignored(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    deps = webhook_deps(deps)
    session_id = started_session_id(deps, account)
    payload = webhook_payload(session_id, "Approved")
    with RunningServer(create_app(deps)) as http:
        client = JsonClient(http.base_url)
        first = client.request_raw(
            "POST", "/webhooks/didit", canonical(payload), signed_headers(payload)
        )
        assert first.status == HTTP_OK, first.body
        replay = client.request_raw(
            "POST", "/webhooks/didit", canonical(payload), signed_headers(payload)
        )
        assert replay.status == HTTP_OK, replay.body
    stored = must_account(deps, account.id)
    assert stored.status is AccountStatus.PENDING_REVIEW
    assert stored.verification_attempts == 1
    assert audit_actions(deps, account).count("identity_check_passed") == 1
    assert audit_actions(deps, account).count("account_verified") == 1


def test_forged_webhook_is_rejected_without_state_change(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    deps = webhook_deps(deps)
    session_id = started_session_id(deps, account)
    payload = webhook_payload(session_id, "Approved")
    forged = signed_headers(payload, secret="fake wrong secret")
    with RunningServer(create_app(deps)) as http:
        client = JsonClient(http.base_url)
        response = client.request_raw(
            "POST", "/webhooks/didit", canonical(payload), forged
        )
        assert response.status == HTTP_UNAUTHORIZED, response.body
        stale = signed_headers(payload)
        stale["X-Timestamp"] = str(int(START.timestamp()) - 3600)
        response = client.request_raw(
            "POST", "/webhooks/didit", canonical(payload), stale
        )
        assert response.status == HTTP_UNAUTHORIZED, response.body
    stored = must_account(deps, account.id)
    assert stored.status is AccountStatus.VERIFICATION_PENDING
    session = identity.current_identity_session(deps, account.id)
    assert session.state.value == "pending"


def test_webhook_fails_closed_when_secret_unconfigured(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    payload = webhook_payload(session_id, "Approved")
    with RunningServer(create_app(deps)) as http:
        client = JsonClient(http.base_url)
        response = client.request_raw(
            "POST", "/webhooks/didit", canonical(payload), signed_headers(payload)
        )
        assert response.status == HTTP_UNAVAILABLE, response.body
    assert must_account(deps, account.id).status is (AccountStatus.VERIFICATION_PENDING)


def test_user_api_shows_only_generic_state_in_human_review(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.HUMAN_REVIEW, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    deps.accounts.set_status(
        account.id,
        AccountStatus.HUMAN_REVIEW,
        "manual_review:secret reviewer note",
        START,
    )
    deps.accounts.set_account_token_hash(
        account.id, hashlib.sha256(b"faketoken").hexdigest(), START
    )
    with RunningServer(create_app(deps)) as http:
        client = JsonClient(http.base_url)
        response = client.request(
            "GET",
            f"/accounts/{int(account.id)}",
            None,
            bearer("faketoken"),
        )
        assert response.status == HTTP_OK, response.body
        assert response.body["status"] == "pending_review"
        verification = client.request(
            "GET",
            f"/accounts/{int(account.id)}/verification",
            None,
            bearer("faketoken"),
        )
        assert verification.body == GENERIC_WAIT
    assert "human_review" not in str(response.body)
    assert "secret reviewer note" not in str(response.body)
    assert "human_review" not in str(verification.body)


def test_identity_check_start_endpoint_returns_generic_state(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.VERIFICATION_PENDING, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    deps.accounts.set_account_token_hash(
        account.id, hashlib.sha256(b"faketoken").hexdigest(), START
    )
    with RunningServer(create_app(deps)) as http:
        client = JsonClient(http.base_url)
        response = client.request(
            "POST",
            f"/accounts/{int(account.id)}/identity-check",
            {},
            bearer("faketoken"),
        )
        assert response.status == HTTP_OK, response.body
        assert response.body["status"] == "verification_in_progress"
        assert str(response.body["start_url"]).startswith("https://")
        state = client.request(
            "GET",
            f"/accounts/{int(account.id)}/verification",
            None,
            bearer("faketoken"),
        )
        assert state.body == GENERIC_WAIT


class RecordingTransport:
    def __init__(self, responses: list[tuple[int, dict[str, object]]]) -> None:
        self.responses = responses
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> tuple[int, bytes]:
        self.requests.append(request)
        status, payload = self.responses.pop(0)
        return status, json.dumps(payload).encode()


def didit_provider(
    transport: RecordingTransport, tmp_path: Path
) -> DiditIdentityProvider:
    env = make_service_env(tmp_path)
    settings = DiditSettings(
        api_key=FAKE_API_KEY,
        workflow_id="fakeworkflow",
        callback_url="https://accounts.example.invalid/verified",
    )
    return DiditIdentityProvider(settings, env.clock, transport)


def test_didit_session_creation_request_shape(tmp_path: Path) -> None:
    transport = RecordingTransport(
        [(201, {"session_id": "fake-session-1", "url": "https://didit.example/s"})]
    )
    provider = didit_provider(transport, tmp_path)
    result = provider.start_session(IdentityCheckRequest(AccountId(7), "Asha Rao"))
    assert isinstance(result, Ok)
    assert result.value.provider_session_id == "fake-session-1"
    assert result.value.start_url == "https://didit.example/s"
    request = transport.requests[0]
    assert request.full_url == "https://verification.didit.me/v3/session/"
    assert request.get_header("X-api-key") == FAKE_API_KEY
    assert request.get_header("User-agent") == "ClaimsMailer/0.1.0"
    raw = request.data if isinstance(request.data, bytes) else b"{}"
    body = json.loads(raw.decode())
    assert body["workflow_id"] == "fakeworkflow"
    assert body["vendor_data"] == "7"
    assert body["callback"] == "https://accounts.example.invalid/verified"


def test_didit_decision_mapping_duplicate_and_fingerprint(tmp_path: Path) -> None:
    decision: dict[str, object] = {
        "status": "Declined",
        "decision": {
            "id_verifications": [
                {
                    "document_type": "passport",
                    "document_number": "FAKE12345",
                    "issuing_state": "IN",
                    "first_name": "Asha",
                    "last_name": "Rao",
                    "warnings": [
                        {"risk": "DUPLICATED_FACE", "log_type": "warning"},
                        {"risk": "LOW_FACE_MATCH_SIMILARITY", "log_type": "error"},
                    ],
                }
            ]
        },
    }
    transport = RecordingTransport([(200, decision)])
    provider = didit_provider(transport, tmp_path)
    result = provider.fetch_outcome("fake-session-1", "Asha Rao")
    assert isinstance(result, Ok)
    outcome = result.value
    assert outcome is not None
    assert outcome.decision is IdentityDecision.FAILED
    assert outcome.document_type is IdentityDocumentType.PASSPORT
    assert outcome.name_match is IdentityNameMatch.MATCH
    assert outcome.duplicate_identity is True
    assert "DUPLICATED_FACE" in outcome.failure_reasons
    assert outcome.identity_fingerprint is not None
    assert "FAKE12345" not in outcome.identity_fingerprint


def test_didit_provider_errors_are_typed(tmp_path: Path) -> None:
    transport = RecordingTransport([(500, {"detail": "boom"})])
    provider = didit_provider(transport, tmp_path)
    result = provider.start_session(IdentityCheckRequest(AccountId(7), "Asha Rao"))
    assert isinstance(result, Err)
    assert result.error.code == "didit_http_500"
    assert "boom" not in result.error.message


def test_didit_config_from_environment_and_production_fail_closed() -> None:
    base = {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_IDENTITY_CHECK_ENABLED": "true",
        "SERVICE_DIDIT_API_KEY": FAKE_API_KEY,
        "SERVICE_DIDIT_WORKFLOW_ID": "fakeworkflow",
        "SERVICE_DIDIT_WEBHOOK_SECRET": FAKE_WEBHOOK_SECRET,
        "SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS": "45",
    }
    settings = settings_from_mapping(base)
    assert settings.config.didit_workflow_id == "fakeworkflow"
    assert settings.config.identity_document_retention_days == RETENTION_DAYS
    production = {
        **base,
        "SERVICE_ENV": "production",
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "fake-resend-key-for-tests",
        "SERVICE_OTP_FROM_ADDRESS": "codes@accounts.example.com",
        "SERVICE_HOST": "0.0.0.0",
    }
    del production["SERVICE_DIDIT_WEBHOOK_SECRET"]
    with pytest.raises(ServiceConfigurationError, match="SERVICE_DIDIT"):
        settings_from_mapping(production)
    invalid = {**base, "SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS": "0"}
    with pytest.raises(ServiceConfigurationError, match="RETENTION"):
        settings_from_mapping(invalid)


def test_desktop_gate_maps_hidden_states_to_generic_pending() -> None:
    from mailer.application.account_state import kind_for_status
    from mailer.domain.account import AccountStatus as DesktopStatus
    from mailer.domain.account import GateKind

    assert kind_for_status(DesktopStatus.VERIFICATION_PENDING) is (
        GateKind.PENDING_REVIEW
    )
    assert kind_for_status(DesktopStatus.HUMAN_REVIEW) is GateKind.PENDING_REVIEW
    assert kind_for_status(DesktopStatus.PERMANENTLY_BANNED) is GateKind.REJECTED


def test_existing_database_gains_verification_columns(tmp_path: Path) -> None:
    import sqlite3

    from service.infra.db import ServiceDatabase
    from service.infra.repositories import AccountRepository

    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE accounts (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
        " business_name TEXT NOT NULL, business_email TEXT NOT NULL UNIQUE,"
        " sending_domain TEXT NOT NULL, intended_use TEXT NOT NULL,"
        " status TEXT NOT NULL, email_verified INTEGER NOT NULL DEFAULT 0,"
        " domain_verified INTEGER NOT NULL DEFAULT 0,"
        " domain_proof_value TEXT NOT NULL, account_token_hash TEXT NOT NULL,"
        " risk_score INTEGER, decision_reason TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
        "CREATE TABLE identity_sessions (account_id INTEGER PRIMARY KEY,"
        " provider_session_id TEXT NOT NULL UNIQUE, state TEXT NOT NULL,"
        " document_type TEXT, name_match TEXT, created_at TEXT NOT NULL,"
        " expires_at TEXT NOT NULL, decided_at TEXT);"
        "INSERT INTO accounts VALUES (1, 'Asha Rao', 'Asha Traders',"
        " 'asha@asha.example', 'asha.example', 'Updates', 'pending_review',"
        " 1, 1, 'proof', 'hash', NULL, '', '2026-12-16T12:00:00+00:00',"
        " '2026-12-16T12:00:00+00:00');"
    )
    connection.commit()
    connection.close()
    database = ServiceDatabase(path)
    account = AccountRepository(database).get_by_email("asha@asha.example")
    assert account is not None
    assert account.verification_attempts == 0
    assert account.duplicate_identity is False
    database.close()
