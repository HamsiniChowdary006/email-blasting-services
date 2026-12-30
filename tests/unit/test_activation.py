from pathlib import Path

from tests.fakes.service_env import ServiceEnv, make_service_env

from mailer.domain.errors import Err, Ok
from service.application import activation, licensing, review
from service.domain.activation import (
    ActivationStatus,
    ChecklistItem,
    activation_status_for,
)
from service.domain.records import (
    REQUIRED_DOCUMENT_KINDS,
    Account,
    AccountId,
    AccountStatus,
    DocumentId,
    DocumentMeta,
    NewAccount,
)

ALL_ITEMS = tuple(ChecklistItem)


def make_account(
    env: ServiceEnv,
    status: AccountStatus = AccountStatus.PENDING_REVIEW,
    email: str = "asha@asha.example.com",
) -> Account:
    now = env.clock.now()
    account_id = env.deps.accounts.create(
        NewAccount(
            name="Asha Rao",
            business_name="Asha Traders",
            business_email=email,
            sending_domain="asha.example.com",
            intended_use="Customer updates",
            domain_proof_value="proof-value",
            account_token_hash="hash-value",
        ),
        now,
    )
    env.deps.accounts.set_email_verified(account_id, now)
    env.deps.accounts.set_domain_verified(account_id, now)
    env.deps.accounts.set_status(account_id, status, "test", now)
    for kind in REQUIRED_DOCUMENT_KINDS:
        env.deps.documents.add(
            DocumentMeta(
                DocumentId(0),
                account_id,
                kind,
                f"{kind.value}.pdf",
                "application/pdf",
                128,
                "a" * 64,
                now,
            ),
            f"test/{kind.value}",
        )
    account = env.deps.accounts.get(account_id)
    assert account is not None
    return account


def sign_all(env: ServiceEnv, account_id: AccountId) -> None:
    result = activation.sign_off_checklist(
        env.deps,
        account_id,
        tuple((item, f"checked {item.value}") for item in ALL_ITEMS),
    )
    assert isinstance(result, Ok), result
    assert result.value.complete


def test_exact_activation_status_mapping() -> None:
    assert activation_status_for(AccountStatus.PENDING_EMAIL, False) is (
        ActivationStatus.INCOMPLETE
    )
    assert activation_status_for(AccountStatus.VERIFICATION_PENDING, False) is (
        ActivationStatus.INCOMPLETE
    )
    assert activation_status_for(AccountStatus.PENDING_REVIEW, False) is (
        ActivationStatus.INCOMPLETE
    )
    assert activation_status_for(AccountStatus.PENDING_REVIEW, True) is (
        ActivationStatus.PENDING
    )
    assert activation_status_for(AccountStatus.HUMAN_REVIEW, True) is (
        ActivationStatus.PENDING
    )
    assert activation_status_for(AccountStatus.APPROVED, True) is (
        ActivationStatus.APPROVED
    )
    assert activation_status_for(AccountStatus.REJECTED, True) is (
        ActivationStatus.NOT_APPROVED
    )
    assert activation_status_for(AccountStatus.PERMANENTLY_BANNED, True) is (
        ActivationStatus.NOT_APPROVED
    )
    assert activation_status_for(AccountStatus.SUSPENDED, True) is (
        ActivationStatus.NOT_APPROVED
    )
    assert [status.value for status in ActivationStatus] == [
        "Pending",
        "Incomplete",
        "Approved",
        "Not Approved",
    ]


def test_checklist_covers_audit_items_36_to_66() -> None:
    assert [item.value for item in ChecklistItem] == [
        "aws_account_name",
        "business_registration_match",
        "authorisations",
        "branding_authorisation",
        "list_source",
        "list_consent_records",
        "sample_email",
        "subject_line",
        "landing_page",
        "signup_form",
        "reply_mailbox_test",
        "declarations_signed",
        "mismatch_correction",
    ]


def test_approve_blocked_until_checklist_signed_off(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        account = make_account(env)
        blocked = review.decide_review(env.deps, account.id, True, "looks fine")
        assert isinstance(blocked, Err)
        assert blocked.error.code == "checklist_incomplete"
        sign_all(env, account.id)
        approved = review.decide_review(env.deps, account.id, True, "checked")
        assert isinstance(approved, Ok), approved
        assert approved.value.status is AccountStatus.APPROVED
    finally:
        env.database.close()


def test_sign_off_requires_evidence_for_each_item(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        account = make_account(env)
        result = activation.sign_off_checklist(
            env.deps, account.id, ((ChecklistItem.AWS_ACCOUNT_NAME, "  "),)
        )
        assert isinstance(result, Err)
        assert result.error.code == "checklist_evidence_required"
        assert not activation.checklist_for(env.deps, account.id).complete
    finally:
        env.database.close()


def test_licence_blocked_until_activation_notice(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        account = make_account(env)
        sign_all(env, account.id)
        approved = review.decide_review(env.deps, account.id, True, "checked")
        assert isinstance(approved, Ok)
        denied = licensing.issue_for_account(env.deps, approved.value)
        assert isinstance(denied, Err)
        assert denied.error.code == "activation_notice_pending"
        notice = activation.issue_activation_notice(
            env.deps, account.id, "notice-2026-001"
        )
        assert isinstance(notice, Ok), notice
        granted = licensing.issue_for_account(env.deps, approved.value)
        assert isinstance(granted, Ok), granted
        actions = [
            event.action for event in env.deps.audit.list_for_account(account.id)
        ]
        assert "checklist_signed_off" in actions
        assert "activation_notice_issued" in actions
    finally:
        env.database.close()


def test_notice_requires_approved_and_complete_checklist(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        pending = make_account(env)
        denied = activation.issue_activation_notice(env.deps, pending.id, "n-1")
        assert isinstance(denied, Err)
        assert denied.error.code == "not_approved"
        legacy = make_account(env, AccountStatus.APPROVED, "legacy@asha.example.com")
        denied = activation.issue_activation_notice(env.deps, legacy.id, "n-2")
        assert isinstance(denied, Err)
        assert denied.error.code == "checklist_incomplete"
    finally:
        env.database.close()


def test_activation_state_records_status_checklist_and_notice(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    try:
        account = make_account(env)
        state = activation.activation_state(env.deps, account)
        assert state.status is ActivationStatus.PENDING
        assert not state.checklist.complete
        assert state.notice is None
        sign_all(env, account.id)
        approved = review.decide_review(env.deps, account.id, True, "checked")
        assert isinstance(approved, Ok)
        state = activation.activation_state(env.deps, approved.value)
        assert state.status is ActivationStatus.APPROVED
        assert state.checklist.complete
        assert state.notice is None
    finally:
        env.database.close()
