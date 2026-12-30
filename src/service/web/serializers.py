from service.application.identity_progress import PublicVerificationProgress
from service.application.types import (
    ActivationState,
    Evaluation,
    LicenseGrant,
    SignupGrant,
)
from service.domain.identity import IdentityAttempt, IdentitySession
from service.domain.records import (
    Account,
    AccountStatus,
    AuditEvent,
    DocumentMeta,
    txt_name,
    txt_value,
)

PUBLIC_STATUS = {
    AccountStatus.VERIFICATION_PENDING: "pending_review",
    AccountStatus.HUMAN_REVIEW: "pending_review",
    AccountStatus.PERMANENTLY_BANNED: "pending_review",
}
HIDDEN_STATUSES = frozenset(PUBLIC_STATUS)


def account_json(account: Account) -> dict[str, object]:
    return {
        "account_id": int(account.id),
        "name": account.name,
        "business_name": account.business_name,
        "business_email": account.business_email,
        "sending_domain": account.sending_domain,
        "status": PUBLIC_STATUS.get(account.status, account.status.value),
        "email_verified": account.email_verified,
        "domain_verified": account.domain_verified,
        "risk_score": None,
        "decision_reason": "",
    }


def activation_json(state: ActivationState) -> dict[str, object]:
    notice = state.notice
    return {
        "activation_status": state.status.value,
        "submission_complete": state.submission_complete,
        "checklist": {
            "complete": state.checklist.complete,
            "missing": [item.value for item in state.checklist.missing],
            "entries": [
                {
                    "item": entry.item.value,
                    "evidence": entry.evidence,
                    "signed_by": entry.signed_by,
                    "signed_at": entry.signed_at.isoformat(),
                }
                for entry in state.checklist.entries
            ],
        },
        "activation_notice": (
            {
                "reference": notice.reference,
                "issued_by": notice.issued_by,
                "issued_at": notice.issued_at.isoformat(),
            }
            if notice is not None
            else None
        ),
    }


def admin_account_json(
    account: Account, activation: ActivationState | None = None
) -> dict[str, object]:
    body: dict[str, object] = {
        **account_json(account),
        "status": account.status.value,
        "risk_score": account.risk_score,
        "decision_reason": account.decision_reason,
        "verification_attempts": account.verification_attempts,
        "duplicate_identity": account.duplicate_identity,
        "identity_fingerprint_present": account.identity_fingerprint is not None,
    }
    if activation is not None:
        body.update(activation_json(activation))
    return body


def verification_json(progress: PublicVerificationProgress) -> dict[str, object]:
    return {
        "status": progress.status,
        "identity_check_available": progress.identity_check_available,
        "documents_required": progress.documents_required,
    }


def signup_json(grant: SignupGrant) -> dict[str, object]:
    body: dict[str, object] = {
        **account_json(grant.account),
        "account_token": grant.account_token,
        "domain_proof": {"txt_name": grant.txt_name, "txt_value": grant.txt_value},
    }
    if grant.dev_code is not None:
        body["dev_code"] = grant.dev_code
    return body


def evaluation_json(evaluation: Evaluation) -> dict[str, object]:
    if evaluation.account.status in HIDDEN_STATUSES:
        risk: dict[str, object] = {
            "score": None,
            "outcome": "verification_in_progress",
            "reasons": [],
        }
    else:
        risk = {
            "score": evaluation.assessment.score,
            "outcome": evaluation.assessment.outcome.value,
            "reasons": list(evaluation.assessment.reasons),
        }
    return {
        **account_json(evaluation.account),
        "risk": risk,
        "domain_proof": {
            "txt_name": txt_name(evaluation.account),
            "txt_value": txt_value(evaluation.account),
        },
    }


def license_json(grant: LicenseGrant) -> dict[str, object]:
    expires = grant.expires_at.isoformat() if grant.expires_at is not None else None
    return {"license_token": grant.token, "expires_at": expires}


def document_json(document: DocumentMeta) -> dict[str, object]:
    return {
        "document_id": int(document.id),
        "kind": document.kind.value,
        "filename": document.filename,
        "content_type": document.content_type,
        "size_bytes": document.size_bytes,
        "sha256": document.sha256,
        "uploaded_at": document.uploaded_at.isoformat(),
    }


def identity_json(session: IdentitySession) -> dict[str, object]:
    return {
        "state": session.state.value,
        "provider_session_id": session.provider_session_id,
        "document_type": session.document_type.value if session.document_type else None,
        "name_match": session.name_match.value if session.name_match else None,
        "decided_at": session.decided_at.isoformat() if session.decided_at else None,
        "expires_at": session.expires_at.isoformat() if session.expires_at else None,
        "attempt_number": session.attempt_number,
        "failure_reasons": list(session.failure_reasons),
        "duplicate_identity": session.duplicate_identity,
    }


def attempt_json(attempt: IdentityAttempt) -> dict[str, object]:
    return {
        "attempt_number": attempt.attempt_number,
        "provider_session_id": attempt.provider_session_id,
        "state": attempt.state.value,
        "failure_reasons": list(attempt.failure_reasons),
        "duplicate_identity": attempt.duplicate_identity,
        "created_at": attempt.created_at.isoformat(),
        "decided_at": attempt.decided_at.isoformat() if attempt.decided_at else None,
    }


def audit_json(event: AuditEvent) -> dict[str, object]:
    return {
        "id": event.id,
        "account_id": int(event.account_id) if event.account_id is not None else None,
        "at": event.at.isoformat(),
        "actor": event.actor,
        "action": event.action,
        "detail": event.detail,
    }
