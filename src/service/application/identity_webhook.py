from mailer.domain.errors import Err, Ok, Result
from service.application.accounts import failure
from service.application.identity import record_identity_outcome
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.identity_webhook import (
    WebhookEvent,
    parse_webhook_event,
    verify_webhook_signature,
)
from service.domain.records import AuditRecord


def handle_didit_webhook(
    deps: ServiceDeps, raw_body: bytes, headers: dict[str, str]
) -> Result[str, Failure]:
    secret = deps.config.didit_webhook_secret
    if not secret:
        return failure(
            FailureKind.UNAVAILABLE,
            "webhook_not_configured",
            "Webhook receiver is not configured.",
        )
    verified = verify_webhook_signature(secret, raw_body, headers, deps.clock.now())
    if isinstance(verified, Err):
        if deps.rate_limiter.allow("didit-webhook-rejected-audit", 20, 3600):
            audit_system(deps, "didit_webhook_rejected", verified.error)
        return failure(
            FailureKind.UNAUTHORIZED, "bad_signature", "Signature check failed."
        )
    event = verified.value
    if not deps.identity_sessions.claim_webhook_event(event.event_id, deps.clock.now()):
        return Ok("duplicate_event_ignored")
    return process_webhook_event(deps, event)


def process_webhook_event(
    deps: ServiceDeps, event: WebhookEvent
) -> Result[str, Failure]:
    session = deps.identity_sessions.get_by_provider_session_id(event.session_id)
    if session is None:
        if deps.rate_limiter.allow("didit-webhook-unknown-audit", 20, 3600):
            audit_system(deps, "didit_webhook_unknown_session", event.webhook_type)
        return Ok("unknown_session_ignored")
    account = deps.accounts.get(session.account_id)
    expected_name = account.name if account is not None else ""
    outcome = parse_webhook_event(event, expected_name, deps.clock.now())
    if outcome is None:
        return Ok("event_ignored")
    recorded = record_identity_outcome(deps, outcome)
    if isinstance(recorded, Err):
        return Ok("event_ignored")
    return Ok("processed")


def audit_system(deps: ServiceDeps, action: str, detail: str) -> None:
    deps.audit.append(
        AuditRecord(None, deps.clock.now(), "system", action, detail[:200])
    )
