from mailer.domain.errors import Err, Ok, Result
from service.application.types import (
    ActivationState,
    Failure,
    FailureKind,
    ServiceDeps,
)
from service.domain.activation import (
    ActivationNotice,
    ChecklistEntry,
    ChecklistItem,
    VerificationChecklist,
    activation_status_for,
)
from service.domain.identity import person_half_satisfied
from service.domain.records import (
    REQUIRED_DOCUMENT_KINDS,
    Account,
    AccountId,
    AccountStatus,
    AuditRecord,
    DocumentKind,
)

MIN_EVIDENCE_CHARS = 3
MAX_EVIDENCE_CHARS = 500
MAX_REFERENCE_CHARS = 200
SIGN_OFF_BLOCKED = frozenset({AccountStatus.REJECTED, AccountStatus.PERMANENTLY_BANNED})


def failure(kind: FailureKind, code: str, message: str) -> Err[Failure]:
    return Err(Failure(kind, code, message))


def checklist_for(deps: ServiceDeps, account_id: AccountId) -> VerificationChecklist:
    return VerificationChecklist(deps.activation.checklist_entries(account_id))


def checklist_complete(deps: ServiceDeps, account_id: AccountId) -> bool:
    return checklist_for(deps, account_id).complete


def submission_complete(deps: ServiceDeps, account: Account) -> bool:
    if not (account.email_verified and account.domain_verified):
        return False
    present = {doc.kind for doc in deps.documents.list_for_account(account.id)}
    required = REQUIRED_DOCUMENT_KINDS
    session = deps.identity_sessions.get_for_account(account.id)
    if (
        deps.config.identity_check_enabled
        and session is not None
        and person_half_satisfied(session)
    ):
        required = required - {DocumentKind.GOVERNMENT_ID}
    return required <= present


def activation_state(deps: ServiceDeps, account: Account) -> ActivationState:
    complete = submission_complete(deps, account)
    return ActivationState(
        status=activation_status_for(account.status, complete),
        checklist=checklist_for(deps, account.id),
        notice=deps.activation.notice_for(account.id),
        submission_complete=complete,
    )


def sign_off_checklist(
    deps: ServiceDeps,
    account_id: AccountId,
    sign_offs: tuple[tuple[ChecklistItem, str], ...],
) -> Result[VerificationChecklist, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status in SIGN_OFF_BLOCKED:
        return failure(
            FailureKind.CONFLICT,
            "not_approved",
            "Checklist sign-off is closed for a Not Approved account.",
        )
    invalid = invalid_sign_off(sign_offs)
    if invalid is not None:
        return invalid
    now = deps.clock.now()
    for item, evidence in sign_offs:
        deps.activation.save_checklist_entry(
            ChecklistEntry(account_id, item, evidence.strip(), "admin", now)
        )
        audit(
            deps,
            account,
            "checklist_signed_off",
            f"item={item.value} evidence={evidence.strip()[:200]}",
        )
    return Ok(checklist_for(deps, account_id))


def invalid_sign_off(
    sign_offs: tuple[tuple[ChecklistItem, str], ...],
) -> Err[Failure] | None:
    if not sign_offs:
        return failure(
            FailureKind.VALIDATION,
            "checklist_evidence_required",
            "Sign off at least one checklist item with evidence.",
        )
    for _item, evidence in sign_offs:
        cleaned = evidence.strip()
        if len(cleaned) < MIN_EVIDENCE_CHARS:
            return failure(
                FailureKind.VALIDATION,
                "checklist_evidence_required",
                "Each signed-off checklist item needs evidence.",
            )
        if len(cleaned) > MAX_EVIDENCE_CHARS:
            return failure(
                FailureKind.VALIDATION,
                "checklist_evidence_too_long",
                "Checklist evidence is too long.",
            )
    return None


def checklist_blocked(deps: ServiceDeps, account: Account) -> Err[Failure] | None:
    checklist = checklist_for(deps, account.id)
    if checklist.complete:
        return None
    missing = ",".join(item.value for item in checklist.missing)
    return failure(
        FailureKind.VALIDATION,
        "checklist_incomplete",
        f"Verification checklist incomplete: {missing}",
    )


def issue_activation_notice(
    deps: ServiceDeps, account_id: AccountId, reference: str
) -> Result[ActivationNotice, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status is not AccountStatus.APPROVED:
        return failure(
            FailureKind.CONFLICT,
            "not_approved",
            "An Activation Notice needs an Approved account.",
        )
    blocked = checklist_blocked(deps, account)
    if blocked is not None:
        return blocked
    cleaned = reference.strip()
    if not cleaned or len(cleaned) > MAX_REFERENCE_CHARS:
        return failure(
            FailureKind.VALIDATION,
            "activation_notice_reference_required",
            "Record the Activation Notice reference.",
        )
    existing = deps.activation.notice_for(account_id)
    if existing is not None:
        return failure(
            FailureKind.CONFLICT,
            "activation_notice_already_issued",
            f"Activation Notice already issued: {existing.reference}",
        )
    notice = ActivationNotice(account_id, cleaned, "admin", deps.clock.now())
    deps.activation.save_notice(notice)
    audit(deps, account, "activation_notice_issued", f"reference={cleaned}")
    return Ok(notice)


def notice_issued(deps: ServiceDeps, account_id: AccountId) -> bool:
    return deps.activation.notice_for(account_id) is not None


def audit(deps: ServiceDeps, account: Account, action: str, detail: str) -> None:
    deps.audit.append(
        AuditRecord(account.id, deps.clock.now(), "admin", action, detail)
    )


def identity_ready(deps: ServiceDeps, account: Account) -> bool:
    session = deps.identity_sessions.get_for_account(account.id)
    return (
        account.status is AccountStatus.VERIFICATION_PENDING
        and account.email_verified
        and account.domain_verified
        and not account.duplicate_identity
        and session is not None
        and person_half_satisfied(session)
    )


def approve_if_identity_passed(deps: ServiceDeps, account: Account) -> Account:
    if not identity_ready(deps, account):
        return account
    now = deps.clock.now()
    approved = checklist_complete(deps, account.id)
    status = AccountStatus.APPROVED if approved else AccountStatus.PENDING_REVIEW
    reason = "identity_verified" if approved else "identity_verified_checklist_pending"
    deps.accounts.set_status(account.id, status, reason, now)
    updated = deps.accounts.get(account.id)
    if updated is None:
        raise LookupError("account vanished after write")
    deps.audit.append(
        AuditRecord(
            updated.id, now, "system", "account_verified", "identity_check_passed"
        )
    )
    return updated
