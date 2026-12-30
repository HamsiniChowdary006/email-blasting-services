from dataclasses import replace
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
    seeded_account,
    started_session_id,
    upload,
)
from tests.fakes.service_env import (
    START,
    issue_activation_notice,
    make_service_env,
    sign_checklist,
)

from mailer.domain.errors import Ok
from service.application import accounts as account_cases
from service.application import identity, licensing, review
from service.application.types import ServiceDeps, SignupRequest
from service.domain.identity import IdentityDecision, IdentityNameMatch
from service.domain.records import (
    Account,
    AccountStatus,
    DocumentKind,
    txt_name,
    txt_value,
)
from service.infra.adapters import FakeDomainIntel
from service.infra.identity_fake import FakeIdentityProvider, ScriptedIdentityDetails
from service.web import serializers

PENDING = AccountStatus.VERIFICATION_PENDING
HUMAN = AccountStatus.HUMAN_REVIEW
BANNED = AccountStatus.PERMANENTLY_BANNED
MAX_ATTEMPTS = 3
DEFAULT_RETENTION_DAYS = 30


def fail_attempt(
    deps: ServiceDeps, fake: FakeIdentityProvider, account: Account
) -> None:
    session_id = started_session_id(deps, account)
    outcome = fake.script_outcome(
        session_id,
        IdentityDecision.FAILED,
        details=ScriptedIdentityDetails(failure_reasons=("LOW_FACE_MATCH_SIMILARITY",)),
    )
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)


def test_three_fails_move_to_hidden_human_review(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    fail_attempt(deps, fake, account)
    assert must_account(deps, account.id).status is PENDING
    fail_attempt(deps, fake, account)
    assert must_account(deps, account.id).status is PENDING
    fail_attempt(deps, fake, account)
    stored = must_account(deps, account.id)
    assert stored.status is HUMAN
    assert stored.verification_attempts == MAX_ATTEMPTS
    assert error_code(identity.start_identity_check(deps, account.id)) == (
        "verification_in_progress"
    )
    assert len(fake.requests) == MAX_ATTEMPTS
    assert error_code(licensing.issue_for_account(deps, stored)) == "not_approved"
    actions = audit_actions(deps, account)
    assert actions.count("identity_check_failed") == MAX_ATTEMPTS
    assert "verification_human_review" in actions


def test_attempt_counter_is_server_side_and_survives_new_client(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    fail_attempt(deps, fake, account)
    fresh_deps, fresh_fake = enabled_deps(env)
    fail_attempt(fresh_deps, fresh_fake, account)
    fail_attempt(fresh_deps, fresh_fake, account)
    stored = must_account(fresh_deps, account.id)
    assert stored.verification_attempts == MAX_ATTEMPTS
    assert stored.status is HUMAN


def test_pass_waits_for_checklist_then_licence_after_notice(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    stored = must_account(deps, account.id)
    assert stored.status is AccountStatus.PENDING_REVIEW
    assert error_code(licensing.issue_for_account(deps, stored)) == "not_approved"
    upload(deps, stored, BUSINESS_KINDS)
    sign_checklist(env, int(account.id))
    approved = review.decide_review(deps, account.id, True, "checked")
    assert isinstance(approved, Ok)
    assert error_code(licensing.issue_for_account(deps, approved.value)) == (
        "activation_notice_pending"
    )
    issue_activation_notice(env, int(account.id))
    assert isinstance(licensing.issue_for_account(deps, approved.value), Ok)
    assert "account_verified" in audit_actions(deps, account)


def test_pass_before_domain_proof_waits_then_domain_proof_pends(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, PENDING, "asha@asha-traders.example", domain_verified=False
    )
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.PASSED)
    assert must_account(deps, account.id).status is PENDING
    env.dns.add(txt_name(account), txt_value(account))
    result = account_cases.verify_domain(deps, must_account(deps, account.id))
    assert isinstance(result, Ok)
    assert result.value.account.status is AccountStatus.PENDING_REVIEW


def test_pass_with_name_mismatch_goes_to_human_review(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    decided_session(
        deps, fake, account, IdentityDecision.PASSED, IdentityNameMatch.MISMATCH
    )
    assert must_account(deps, account.id).status is HUMAN
    assert (
        error_code(licensing.issue_for_account(deps, must_account(deps, account.id)))
        == "not_approved"
    )


def test_provider_in_review_goes_to_human_review(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    decided_session(deps, fake, account, IdentityDecision.IN_REVIEW)
    assert must_account(deps, account.id).status is HUMAN


def test_duplicate_flag_goes_straight_to_review_without_fresh_attempts(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    outcome = fake.script_outcome(
        session_id,
        IdentityDecision.PASSED,
        details=ScriptedIdentityDetails(
            duplicate_identity=True, failure_reasons=("DUPLICATED_FACE",)
        ),
    )
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)
    stored = must_account(deps, account.id)
    assert stored.status is HUMAN
    assert stored.duplicate_identity is True
    assert stored.verification_attempts == 1
    assert error_code(identity.start_identity_check(deps, account.id)) == (
        "verification_in_progress"
    )
    assert "duplicate_identity_flagged" in audit_actions(deps, account)


def test_same_identity_fingerprint_on_second_account_is_duplicate(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    first = seeded_account(env, PENDING, "asha@asha-traders.example")
    second = seeded_account(env, PENDING, "asha.other@other.example")
    deps, fake = enabled_deps(env)
    first_id = started_session_id(deps, first)
    passed = fake.script_outcome(
        first_id,
        IdentityDecision.PASSED,
        details=ScriptedIdentityDetails(identity_fingerprint="fake-doc-hash-1"),
    )
    assert isinstance(identity.record_identity_outcome(deps, passed), Ok)
    assert must_account(deps, first.id).status is AccountStatus.PENDING_REVIEW
    second_id = started_session_id(deps, second)
    again = fake.script_outcome(
        second_id,
        IdentityDecision.PASSED,
        details=ScriptedIdentityDetails(identity_fingerprint="fake-doc-hash-1"),
    )
    assert isinstance(identity.record_identity_outcome(deps, again), Ok)
    stored = must_account(deps, second.id)
    assert stored.status is HUMAN
    assert stored.duplicate_identity is True
    assert must_account(deps, first.id).status is AccountStatus.PENDING_REVIEW


def test_human_review_approve_and_reject_to_permanent_ban(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, HUMAN, "asha@asha-traders.example")
    deps, _fake = enabled_deps(env)
    queue = review.review_queue(deps)
    assert [int(item.account.id) for item in queue] == [int(account.id)]
    rejected = review.decide_review(deps, account.id, False, "not the owner")
    assert isinstance(rejected, Ok)
    assert rejected.value.status is BANNED
    actions = audit_actions(deps, account)
    assert "review_rejected" in actions
    assert "account_permanently_banned" in actions
    assert error_code(licensing.issue_for_account(deps, rejected.value)) == (
        "not_approved"
    )


def test_human_review_approve_needs_no_uploaded_documents(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, HUMAN, "asha@asha-traders.example")
    deps, _fake = enabled_deps(env)
    sign_checklist(env, int(account.id))
    approved = review.decide_review(deps, account.id, True, "checked in provider")
    assert isinstance(approved, Ok)
    assert approved.value.status is AccountStatus.APPROVED
    issue_activation_notice(env, int(account.id))
    assert isinstance(licensing.issue_for_account(deps, approved.value), Ok)
    assert "review_approved" in audit_actions(deps, account)


def test_banned_identity_cannot_reregister(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    session_id = started_session_id(deps, account)
    outcome = fake.script_outcome(
        session_id,
        IdentityDecision.FAILED,
        details=ScriptedIdentityDetails(identity_fingerprint="fake-doc-hash-9"),
    )
    assert isinstance(identity.record_identity_outcome(deps, outcome), Ok)
    deps.accounts.set_status(account.id, HUMAN, "attempts_exhausted", START)
    assert isinstance(review.decide_review(deps, account.id, False, "fraud"), Ok)
    same_email = account_cases.signup(
        deps,
        SignupRequest(
            "Asha Rao",
            "Asha Traders",
            "asha@asha-traders.example",
            "asha-traders.example",
            "Updates",
            "127.0.0.1",
        ),
    )
    assert error_code(same_email) == "email_taken"
    second = seeded_account(env, PENDING, "asha.new@new.example")
    second_id = started_session_id(deps, second)
    again = fake.script_outcome(
        second_id,
        IdentityDecision.PASSED,
        details=ScriptedIdentityDetails(identity_fingerprint="fake-doc-hash-9"),
    )
    assert isinstance(identity.record_identity_outcome(deps, again), Ok)
    stored = must_account(deps, second.id)
    assert stored.status is HUMAN
    assert error_code(licensing.issue_for_account(deps, stored)) == "not_approved"
    assert error_code(identity.start_identity_check(deps, second.id)) == (
        "verification_in_progress"
    )


def test_evaluate_routes_to_identity_when_enabled(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.PENDING_EMAIL, "asha@asha-traders.example"
    )
    deps, _fake = enabled_deps(env)
    result = account_cases.evaluate(deps, account)
    assert isinstance(result, Ok)
    assert result.value.account.status is PENDING
    grey = seeded_account(env, AccountStatus.PENDING_EMAIL, "grey@grey.example")
    young = replace(deps, intel=FakeDomainIntel(age_days=10, website_live=False))
    grey_result = account_cases.evaluate(young, must_account(deps, grey.id))
    assert isinstance(grey_result, Ok)
    assert grey_result.value.account.status is AccountStatus.PENDING_REVIEW


def test_start_requires_email_otp_first(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    env.database.connection.execute(
        "UPDATE accounts SET email_verified = 0 WHERE id = ?", (int(account.id),)
    )
    result = identity.start_identity_check(deps, must_account(deps, account.id).id)
    assert error_code(result) == "email_not_verified"
    assert fake.requests == []


@pytest.mark.parametrize("status", [PENDING, HUMAN, BANNED])
def test_sending_licence_locked_in_unverified_states(
    tmp_path: Path, status: AccountStatus
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, status, "asha@asha-traders.example")
    deps, _fake = enabled_deps(env)
    assert error_code(licensing.issue_for_account(deps, account)) == "not_approved"
    assert deps.licenses.latest_for_account(account.id) is None


def test_user_serializer_never_exposes_review_state_or_notes(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    for index, status in enumerate((PENDING, HUMAN, BANNED)):
        account = seeded_account(env, status, f"user{index}@x.example")
        deps = env.deps
        deps.accounts.set_status(
            account.id, status, "manual_review:secret reviewer note", START
        )
        deps.accounts.set_risk(account.id, 77, "duplicate_identity", START)
        body = serializers.account_json(must_account(deps, account.id))
        assert body["status"] == "pending_review"
        assert body["decision_reason"] == ""
        assert body["risk_score"] is None
        assert "secret reviewer note" not in str(body)
        assert "human_review" not in str(body)
        assert "permanently_banned" not in str(body)


def test_review_queue_carries_attempts_and_failure_reasons(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, "asha@asha-traders.example")
    deps, fake = enabled_deps(env)
    for _ in range(3):
        fail_attempt(deps, fake, account)
    item = review.review_queue(deps)[0]
    assert item.account.status is HUMAN
    assert [attempt.attempt_number for attempt in item.attempts] == [1, 2, 3]
    assert item.attempts[-1].failure_reasons == ("LOW_FACE_MATCH_SIMILARITY",)
    upload(deps, must_account(deps, account.id), (DocumentKind.GOVERNMENT_ID,))
    assert review.review_queue(deps)[0].documents


def test_document_retention_purge_only_for_decided_accounts(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    decided = seeded_account(env, HUMAN, "asha@asha-traders.example")
    pending = seeded_account(env, AccountStatus.PENDING_REVIEW, "grey@grey.example")
    deps, _fake = enabled_deps(env)
    upload(deps, decided, (DocumentKind.GOVERNMENT_ID,))
    upload(deps, pending, (DocumentKind.GOVERNMENT_ID,))
    sign_checklist(env, int(decided.id))
    assert isinstance(review.decide_review(deps, decided.id, True, "checked"), Ok)
    env.clock.value = START + timedelta(days=31)
    purged = review.purge_expired_documents(deps)
    assert purged == 1
    assert deps.documents.list_for_account(decided.id) == ()
    assert deps.documents.list_for_account(pending.id)
    assert "documents_purged" in audit_actions(deps, decided)
    assert deps.config.identity_document_retention_days == DEFAULT_RETENTION_DAYS


def test_grey_zone_failures_also_exhaust_into_human_review(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = grey_account(env)
    deps, fake = enabled_deps(env)
    for _ in range(3):
        fail_attempt(deps, fake, account)
    assert must_account(deps, account.id).status is HUMAN
    sign_checklist(env, int(account.id))
    approved = review.decide_review(deps, account.id, True, "manual check passed")
    assert isinstance(approved, Ok)


def test_flag_off_evaluate_waits_for_checklist(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(
        env, AccountStatus.PENDING_EMAIL, "asha@asha-traders.example"
    )
    result = account_cases.evaluate(env.deps, account)
    assert isinstance(result, Ok)
    assert result.value.account.status is AccountStatus.PENDING_REVIEW
    assert replace(env.deps.config).identity_check_enabled is False
