from service.application.accounts import txt_name, txt_value
from service.application.types import Evaluation, LicenseGrant, SignupGrant
from service.domain.identity import IdentitySession
from service.domain.records import Account, AuditEvent, DocumentMeta


def account_json(account: Account) -> dict[str, object]:
    return {
        "account_id": int(account.id),
        "name": account.name,
        "business_name": account.business_name,
        "business_email": account.business_email,
        "sending_domain": account.sending_domain,
        "status": account.status.value,
        "email_verified": account.email_verified,
        "domain_verified": account.domain_verified,
        "risk_score": account.risk_score,
        "decision_reason": account.decision_reason,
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
    return {
        **account_json(evaluation.account),
        "risk": {
            "score": evaluation.assessment.score,
            "outcome": evaluation.assessment.outcome.value,
            "reasons": list(evaluation.assessment.reasons),
        },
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
