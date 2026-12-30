from pathlib import Path
from typing import Mapping

from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from service.application import activation, review
from service.application.identity import identity_label
from service.application.types import (
    ActivationState,
    AdminAccountRow,
    ReviewQueueItem,
    ServiceDeps,
)
from service.domain.activation import CHECKLIST_LABELS, ChecklistItem
from service.domain.identity import IdentityAttempt
from service.domain.records import Account, AccountStatus, AuditEvent, DocumentMeta

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)
TEST_MODE_PROVIDERS = frozenset({"dev", "fake"})
BADGE_BY_STATUS = {
    AccountStatus.APPROVED: "badge-success",
    AccountStatus.PENDING_REVIEW: "badge-warning",
    AccountStatus.PENDING_EMAIL: "badge-todo",
    AccountStatus.REJECTED: "badge-danger",
    AccountStatus.SUSPENDED: "badge-danger",
    AccountStatus.VERIFICATION_PENDING: "badge-todo",
    AccountStatus.HUMAN_REVIEW: "badge-warning",
    AccountStatus.PERMANENTLY_BANNED: "badge-danger",
}


def render(
    template_name: str, status_code: int, context: Mapping[str, object]
) -> HTMLResponse:
    template = TEMPLATES.get_template(template_name)
    return HTMLResponse(template.render(**context), status_code=status_code)


def base_context(
    deps: ServiceDeps, csrf: str, signed_in: bool, notice: str, error: str
) -> dict[str, object]:
    return {
        "product_name": deps.config.product_name,
        "otp_provider": deps.config.otp_provider,
        "test_mode": deps.config.otp_provider in TEST_MODE_PROVIDERS,
        "csrf_token": csrf,
        "signed_in": signed_in,
        "notice": notice,
        "error": error,
    }


def dashboard_context(
    deps: ServiceDeps, csrf: str, notice: str, error: str
) -> dict[str, object]:
    overview = review.admin_overview(deps)
    return {
        **base_context(deps, csrf, True, notice, error),
        "total_count": len(overview.rows),
        "review_count": overview.review_count,
        "approved_count": overview.approved_count,
        "suspended_count": overview.suspended_count,
        "audit_rows": [audit_row(event) for event in deps.audit.list_recent(5)],
    }


def accounts_context(
    deps: ServiceDeps, csrf: str, notice: str, error: str
) -> dict[str, object]:
    overview = review.admin_overview(deps)
    return {
        **base_context(deps, csrf, True, notice, error),
        "rows": [account_row(row) for row in overview.rows],
    }


def review_context(
    deps: ServiceDeps, csrf: str, notice: str, error: str
) -> dict[str, object]:
    overview = review.admin_overview(deps)
    rows = {int(row.account.id): row for row in overview.rows}
    items = [review_item(deps, item, rows) for item in review.review_queue(deps)]
    return {**base_context(deps, csrf, True, notice, error), "items": items}


def review_item(
    deps: ServiceDeps,
    item: ReviewQueueItem,
    rows: dict[int, AdminAccountRow],
) -> dict[str, object]:
    row = rows[int(item.account.id)]
    account = row.account
    return {
        "id": int(account.id),
        "name": account.name,
        "business_name": account.business_name,
        "business_email": account.business_email,
        "sending_domain": account.sending_domain,
        "intended_use": account.intended_use,
        "status": account.status.value,
        "risk_score": account.risk_score if account.risk_score is not None else "—",
        "decision_reason": account.decision_reason,
        "missing_kinds": (
            ""
            if account.status is AccountStatus.HUMAN_REVIEW
            else ", ".join(row.missing_kinds)
        ),
        "email_verified": "yes" if account.email_verified else "no",
        "domain_verified": "yes" if account.domain_verified else "no",
        "documents": [document_row(doc) for doc in item.documents],
        "identity_label": identity_label(deps, item.identity),
        "verification_attempts": account.verification_attempts,
        "duplicate_identity": "yes" if account.duplicate_identity else "no",
        "attempt_rows": [attempt_row(attempt) for attempt in item.attempts],
        **activation_fields(item.activation),
    }


def attempt_row(attempt: IdentityAttempt) -> dict[str, object]:
    return {
        "attempt_number": attempt.attempt_number,
        "state": attempt.state.value,
        "failure_reasons": ", ".join(attempt.failure_reasons) or "none",
        "duplicate_identity": "yes" if attempt.duplicate_identity else "no",
        "created_at": attempt.created_at.isoformat(),
        "decided_at": attempt.decided_at.isoformat() if attempt.decided_at else "—",
    }


def document_row(document: DocumentMeta) -> dict[str, object]:
    return {
        "id": int(document.id),
        "account_id": int(document.account_id),
        "kind": document.kind.value,
        "filename": document.filename,
        "content_type": document.content_type,
        "size_bytes": document.size_bytes,
        "sha256": document.sha256[:12],
        "uploaded_at": document.uploaded_at.isoformat(),
    }


def audit_context(
    deps: ServiceDeps, csrf: str, notice: str, error: str
) -> dict[str, object]:
    return {
        **base_context(deps, csrf, True, notice, error),
        "rows": [audit_row(event) for event in deps.audit.list_recent(100)],
    }


def account_row(row: AdminAccountRow) -> dict[str, object]:
    account = row.account
    return {
        "id": int(account.id),
        "name": account.name,
        "business_name": account.business_name,
        "business_email": account.business_email,
        "sending_domain": account.sending_domain,
        "status": account.status.value,
        "badge": BADGE_BY_STATUS[account.status],
        "decision_reason": account.decision_reason,
        "email_verified": "yes" if account.email_verified else "no",
        "domain_verified": "yes" if account.domain_verified else "no",
        "risk_score": account.risk_score if account.risk_score is not None else "—",
        "licence_label": row.licence_label,
        **activation_fields(row.activation),
    }


def audit_row(event: AuditEvent) -> dict[str, object]:
    return {
        "at": event.at.isoformat(),
        "account_id": int(event.account_id) if event.account_id is not None else "—",
        "actor": event.actor,
        "action": event.action,
        "detail": event.detail,
    }


def activation_fields(state: ActivationState | None) -> dict[str, object]:
    if state is None:
        return {
            "activation_status": "",
            "checklist_complete": False,
            "checklist_missing": "",
            "notice_reference": "",
        }
    return {
        "activation_status": state.status.value,
        "checklist_complete": state.checklist.complete,
        "checklist_missing": ", ".join(item.value for item in state.checklist.missing),
        "notice_reference": state.notice.reference if state.notice else "",
    }


def activation_context(
    deps: ServiceDeps, csrf: str, notice: str, error: str, account: Account
) -> dict[str, object]:
    state = activation.activation_state(deps, account)
    rows = checklist_rows(state)
    return {
        **base_context(deps, csrf, True, notice, error),
        "id": int(account.id),
        "name": account.name,
        "business_name": account.business_name,
        "business_email": account.business_email,
        "sending_domain": account.sending_domain,
        "status": account.status.value,
        "activation_status": state.status.value,
        "licence_label": review.licence_label(deps, account),
        "checklist_rows": rows,
        "checklist_complete": state.checklist.complete,
        "missing_items": ", ".join(item.value for item in state.checklist.missing),
        "notice_reference": state.notice.reference if state.notice else "",
        "notice_issued_by": state.notice.issued_by if state.notice else "",
        "notice_issued_at": (
            state.notice.issued_at.isoformat() if state.notice else ""
        ),
        "can_issue_notice": (
            account.status is AccountStatus.APPROVED
            and state.checklist.complete
            and state.notice is None
        ),
    }


def checklist_rows(state: ActivationState) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for item in ChecklistItem:
        entry = state.checklist.entry_for(item)
        rows.append(
            {
                "item": item.value,
                "label": CHECKLIST_LABELS[item],
                "evidence": entry.evidence if entry else "",
                "signed": entry is not None,
                "signed_by": entry.signed_by if entry else "",
                "signed_at": entry.signed_at.isoformat() if entry else "",
            }
        )
    return rows
