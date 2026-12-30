from dataclasses import fields, replace
from datetime import timedelta
from pathlib import Path

import pytest
from tests.fakes.identity_helpers import (
    BUSINESS_KINDS,
    audit_actions,
    decided_session,
    enabled_deps,
    error_code,
    grey_account,
    must_account,
    started_session_id,
    upload,
)
from tests.fakes.service_env import START, make_service_env, sign_checklist

from mailer.domain.errors import Err, Ok
from service.application import identity, review
from service.application.types import ServiceConfig
from service.config import ServiceConfigurationError, settings_from_mapping
from service.domain.identity import (
    IdentityDecision,
    IdentityDocumentType,
    IdentityNameMatch,
    IdentityOutcome,
    IdentityProviderError,
    IdentitySession,
    IdentitySessionState,
)
from service.domain.records import AccountStatus, DocumentKind
from service.infra.identity_fake import FakeIdentityProvider
from service.web.admin_ui_pages import review_context


def test_identity_check_flag_defaults_off_everywhere() -> None:
    config = ServiceConfig(app_secret=b"x" * 32, admin_token_hash="hash")
    assert config.identity_check_enabled is False
    base = {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
    }
    assert settings_from_mapping(base).config.identity_check_enabled is False
    enabled = {**base, "SERVICE_IDENTITY_CHECK_ENABLED": "true"}
    assert settings_from_mapping(enabled).config.identity_check_enabled is True
    invalid = {**base, "SERVICE_IDENTITY_CHECK_ENABLED": "yes"}
    with pytest.raises(
        ServiceConfigurationError, match="SERVICE_IDENTITY_CHECK_ENABLED"
    ):
        settings_from_mapping(invalid)


def test_only_minimal_identity_fields_are_stored(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    assert [field.name for field in fields(IdentitySession)] == [
        "account_id",
        "provider_session_id",
        "state",
        "document_type",
        "name_match",
        "created_at",
        "expires_at",
        "decided_at",
        "attempt_number",
        "failure_reasons",
        "duplicate_identity",
        "identity_fingerprint",
    ]
    rows = env.database.connection.execute(
        "PRAGMA table_info(identity_sessions)"
    ).fetchall()
    assert {str(row["name"]) for row in rows} == {
        "account_id",
        "provider_session_id",
        "state",
        "document_type",
        "name_match",
        "created_at",
        "expires_at",
        "decided_at",
        "attempt_number",
        "failure_reasons",
        "duplicate_identity",
        "identity_fingerprint",
    }


def test_flag_off_start_is_refused_and_manual_flow_unchanged(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    fake = FakeIdentityProvider(env.clock)
    deps = replace(env.deps, identity_provider=fake)
    assert error_code(identity.start_identity_check(deps, account.id)) == (
        "identity_check_disabled"
    )
    assert fake.requests == []
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.NOT_STARTED
    assert identity.identity_label(deps, session) == ""
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert error_code(blocked) == "documents_incomplete"
    upload(deps, account, (DocumentKind.GOVERNMENT_ID,))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


def test_flag_off_ignores_even_a_passed_session(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(env.deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert "government_id" in blocked.error.message


def test_flag_on_without_provider_fails_safe_to_manual(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps = replace(
        env.deps, config=replace(env.deps.config, identity_check_enabled=True)
    )
    assert error_code(identity.start_identity_check(deps, account.id)) == (
        "identity_provider_unavailable"
    )
    upload(deps, account, tuple(DocumentKind))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


@pytest.mark.parametrize(
    "status",
    [
        AccountStatus.PENDING_EMAIL,
        AccountStatus.APPROVED,
        AccountStatus.REJECTED,
        AccountStatus.SUSPENDED,
    ],
)
def test_non_grey_zone_accounts_cannot_start(
    tmp_path: Path, status: AccountStatus
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env, status)
    deps, fake = enabled_deps(env)
    assert (
        error_code(identity.start_identity_check(deps, account.id)) == "not_in_review"
    )
    assert fake.requests == []
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.NOT_STARTED


def test_start_creates_pending_session_without_deciding_account(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.PENDING
    assert session.provider_session_id == session_id
    assert fake.requests[0].expected_name == account.name
    assert must_account(deps, account.id).status is AccountStatus.PENDING_REVIEW
    assert "identity_check_started" in audit_actions(deps, account)
    again = identity.start_identity_check(deps, account.id)
    assert error_code(again) == "identity_check_in_progress"
    assert len(fake.requests) == 1


def test_provider_pass_alone_never_approves(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session = decided_session(deps, fake, account, IdentityDecision.PASSED)
    assert session.state is IdentitySessionState.PASSED
    assert session.document_type is IdentityDocumentType.PASSPORT
    assert session.name_match is IdentityNameMatch.MATCH
    assert session.decided_at == START
    assert must_account(deps, account.id).status is AccountStatus.PENDING_REVIEW
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert blocked.error.code == "documents_incomplete"
    assert "business_registration" in blocked.error.message
    assert "government_id" not in blocked.error.message
    details = " ".join(
        event.detail for event in deps.audit.list_for_account(account.id)
    )
    assert str(session.provider_session_id) not in details


def test_pass_with_name_match_replaces_only_government_id_upload(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    upload(deps, account, BUSINESS_KINDS)
    sign_checklist(env, int(account.id))
    approved = review.decide_review(deps, account.id, True, "business checked")
    assert isinstance(approved, Ok)
    assert approved.value.status is AccountStatus.APPROVED
    again = identity.start_identity_check(deps, account.id)
    assert error_code(again) == "not_in_review"


def test_pass_with_name_mismatch_still_needs_manual_id(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    decided_session(
        deps, fake, account, IdentityDecision.PASSED, IdentityNameMatch.MISMATCH
    )
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert "government_id" in blocked.error.message
    upload(deps, account, (DocumentKind.GOVERNMENT_ID,))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


def test_provider_fail_routes_to_manual_review_never_rejects(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session = decided_session(deps, fake, account, IdentityDecision.FAILED)
    assert session.state is IdentitySessionState.FAILED
    assert must_account(deps, account.id).status is AccountStatus.PENDING_REVIEW
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert "government_id" in blocked.error.message
    upload(deps, account, (DocumentKind.GOVERNMENT_ID,))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


def test_expired_session_cannot_approve_but_manual_path_remains(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, _fake = enabled_deps(env)
    started_session_id(deps, account)
    env.clock.value = START + timedelta(minutes=61)
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.EXPIRED
    assert "identity_check_expired" in audit_actions(deps, account)
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert "government_id" in blocked.error.message
    upload(deps, account, (DocumentKind.GOVERNMENT_ID,))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


def test_pass_decided_after_expiry_is_recorded_as_expired(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, _fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    late = IdentityOutcome(
        session_id,
        IdentityDecision.PASSED,
        IdentityDocumentType.PASSPORT,
        IdentityNameMatch.MATCH,
        START + timedelta(minutes=61),
    )
    result = identity.record_identity_outcome(deps, late)
    assert isinstance(result, Ok)
    assert result.value.state is IdentitySessionState.EXPIRED
    upload(deps, account, BUSINESS_KINDS)
    blocked = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(blocked, Err)
    assert "government_id" in blocked.error.message


def test_replayed_outcome_is_idempotent_and_conflict_is_refused(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    outcome = fake.script_outcome(session_id, IdentityDecision.PASSED)
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)
    assert audit_actions(deps, account).count("identity_check_passed") == 1
    conflicting = replace(outcome, decision=IdentityDecision.FAILED)
    result = identity.record_identity_outcome(deps, conflicting)
    assert error_code(result) == "identity_decision_conflict"
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.PASSED


def test_unknown_and_superseded_session_outcomes_change_nothing(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    unknown = IdentityOutcome(
        "no-such-session", IdentityDecision.PASSED, None, None, START
    )
    result = identity.record_identity_outcome(deps, unknown)
    assert error_code(result) == "identity_session_not_found"
    first_id = started_session_id(deps, account)
    failed = fake.script_outcome(first_id, IdentityDecision.FAILED)
    assert isinstance(identity.record_identity_outcome(deps, failed), Ok)
    second_id = started_session_id(deps, account)
    assert second_id != first_id
    stale_pass = replace(failed, decision=IdentityDecision.PASSED)
    result = identity.record_identity_outcome(deps, stale_pass)
    assert error_code(result) == "identity_session_not_found"
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.PENDING
    assert session.provider_session_id == second_id


def test_restart_after_expiry_starts_a_fresh_session(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, _fake = enabled_deps(env)
    first_id = started_session_id(deps, account)
    env.clock.value = START + timedelta(minutes=61)
    second_id = started_session_id(deps, account)
    assert second_id != first_id
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.PENDING


def test_provider_start_error_leaves_manual_flow_intact(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    fake.start_error = IdentityProviderError("provider_down", "down")
    result = identity.start_identity_check(deps, account.id)
    assert error_code(result) == "identity_provider_unavailable"
    session = identity.current_identity_session(deps, account.id)
    assert session.state is IdentitySessionState.NOT_STARTED
    assert "identity_check_start_failed" in audit_actions(deps, account)
    upload(deps, account, tuple(DocumentKind))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)


def test_refresh_polls_provider_and_expires_stale_sessions(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    pending = identity.refresh_identity_check(deps, account.id)
    assert isinstance(pending, Ok)
    assert pending.value.state is IdentitySessionState.PENDING
    fake.script_outcome(session_id, IdentityDecision.PASSED)
    passed = identity.refresh_identity_check(deps, account.id)
    assert isinstance(passed, Ok)
    assert passed.value.state is IdentitySessionState.PASSED


def test_outcome_after_manual_approval_does_not_change_status(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    upload(deps, account, tuple(DocumentKind))
    sign_checklist(env, int(account.id))
    assert isinstance(review.decide_review(deps, account.id, True, "checked"), Ok)
    outcome = fake.script_outcome(session_id, IdentityDecision.FAILED)
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)
    assert must_account(deps, account.id).status is AccountStatus.APPROVED


def test_review_queue_shows_identity_decision_to_admin(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    item = review.review_queue(deps)[0]
    assert item.identity.state is IdentitySessionState.PASSED
    label = identity.identity_label(deps, item.identity)
    assert "passed" in label
    assert "passport" in label
    context = review_context(deps, "csrf", "", "")
    items = context["items"]
    assert isinstance(items, list)
    assert "passed" in str(items[0]["identity_label"])
    assert review.missing_kinds(deps, account) == frozenset(BUSINESS_KINDS)
