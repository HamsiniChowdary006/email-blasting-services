import hashlib
import hmac
from dataclasses import dataclass, replace

from mailer.domain.errors import Err, Ok, Result
from service.application.accounts import audit, failure, must_get
from service.application.activation import approve_if_identity_passed
from service.application.identity_progress import (
    HIDDEN_STATUSES,
    STARTABLE_STATUSES,
    PublicVerificationProgress,
)
from service.application.identity_progress import (
    public_verification_progress as progress_for_session,
)
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.identity import (
    MAX_IDENTITY_ATTEMPTS,
    IdentityCheckRequest,
    IdentityNameMatch,
    IdentityOutcome,
    IdentitySession,
    IdentitySessionState,
    apply_outcome,
    can_start,
    expire_if_stale,
    person_half_satisfied,
)
from service.domain.records import (
    REQUIRED_DOCUMENT_KINDS,
    Account,
    AccountId,
    AccountStatus,
    DocumentKind,
)


@dataclass(frozen=True)
class StartedIdentityCheck:
    session: IdentitySession
    start_url: str


def current_identity_session(
    deps: ServiceDeps, account_id: AccountId
) -> IdentitySession:
    stored = deps.identity_sessions.get_for_account(account_id)
    if stored is None:
        return IdentitySession.not_started(account_id)
    current = expire_if_stale(stored, deps.clock.now())
    if current is not stored:
        deps.identity_sessions.save(current)
        deps.identity_sessions.record_attempt(current)
        account = deps.accounts.get(account_id)
        if account is not None:
            audit(deps, account, "system", "identity_check_expired", "state=expired")
            route_after_outcome(deps, account, current)
    return current


def identity_person_half_satisfied(deps: ServiceDeps, account: Account) -> bool:
    if not deps.config.identity_check_enabled:
        return False
    return person_half_satisfied(current_identity_session(deps, account.id))


def required_document_kinds(
    deps: ServiceDeps, account: Account
) -> frozenset[DocumentKind]:
    if identity_person_half_satisfied(deps, account):
        return REQUIRED_DOCUMENT_KINDS - {DocumentKind.GOVERNMENT_ID}
    return REQUIRED_DOCUMENT_KINDS


def public_verification_progress(
    deps: ServiceDeps, account: Account
) -> PublicVerificationProgress:
    if account.status in STARTABLE_STATUSES and not account.duplicate_identity:
        session = current_identity_session(deps, account.id)
    else:
        session = IdentitySession.not_started(account.id)
    return progress_for_session(deps, account, session)


def start_identity_check(
    deps: ServiceDeps, account_id: AccountId
) -> Result[StartedIdentityCheck, Failure]:
    blocked = start_blocked(deps, account_id)
    if isinstance(blocked, Err):
        return blocked
    account = blocked.value
    provider = deps.identity_provider
    if provider is None:
        return provider_unavailable()
    request = IdentityCheckRequest(account.id, account.name)
    started = provider.start_session(request)
    if isinstance(started, Err):
        audit(
            deps, account, "system", "identity_check_start_failed", started.error.code
        )
        return provider_unavailable()
    attempt = deps.accounts.increment_verification_attempts(
        account.id, deps.clock.now()
    )
    session = IdentitySession(
        account.id,
        started.value.provider_session_id,
        IdentitySessionState.PENDING,
        None,
        None,
        deps.clock.now(),
        started.value.expires_at,
        None,
        attempt,
    )
    deps.identity_sessions.save(session)
    deps.identity_sessions.record_attempt(session)
    audit(
        deps,
        account,
        "account",
        "identity_check_started",
        f"state=pending attempt={attempt}",
    )
    return Ok(StartedIdentityCheck(session, started.value.start_url))


def start_blocked(deps: ServiceDeps, account_id: AccountId) -> Result[Account, Failure]:
    if not deps.config.identity_check_enabled:
        return identity_check_disabled()
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    blocked = account_start_blocked(deps, account)
    if blocked is not None:
        return blocked
    current = current_identity_session(deps, account.id)
    account = must_get(deps, account.id)
    if account.status in HIDDEN_STATUSES:
        return verification_in_progress()
    blocked = session_start_blocked(current)
    if blocked is not None:
        return blocked
    return Ok(account)


def account_start_blocked(deps: ServiceDeps, account: Account) -> Err[Failure] | None:
    if account.status in HIDDEN_STATUSES or account.duplicate_identity:
        return verification_in_progress()
    if account.status not in STARTABLE_STATUSES:
        return failure(
            FailureKind.CONFLICT,
            "not_in_review",
            "Identity checks apply only to accounts awaiting verification.",
        )
    if not account.email_verified:
        return failure(
            FailureKind.FORBIDDEN, "email_not_verified", "Verify email first."
        )
    if account.verification_attempts >= MAX_IDENTITY_ATTEMPTS:
        move_to_human_review(deps, account, "attempts_exhausted")
        return verification_in_progress()
    return None


def session_start_blocked(session: IdentitySession) -> Err[Failure] | None:
    if session.state is IdentitySessionState.PENDING:
        return failure(
            FailureKind.CONFLICT,
            "identity_check_in_progress",
            "An identity check is already in progress for this account.",
        )
    if not can_start(session.state):
        return failure(
            FailureKind.CONFLICT,
            "identity_check_already_passed",
            "This account already passed its identity check.",
        )
    return None


def verification_in_progress() -> Err[Failure]:
    return failure(
        FailureKind.CONFLICT,
        "verification_in_progress",
        "Verification is in progress.",
    )


def record_identity_outcome(
    deps: ServiceDeps, outcome: IdentityOutcome
) -> Result[IdentitySession, Failure]:
    stored = deps.identity_sessions.get_by_provider_session_id(
        outcome.provider_session_id
    )
    if stored is None:
        return failure(
            FailureKind.NOT_FOUND,
            "identity_session_not_found",
            "No such identity session.",
        )
    updated = apply_outcome(stored, outcome)
    account = deps.accounts.get(stored.account_id)
    if updated is None:
        if account is not None:
            audit(
                deps,
                account,
                "system",
                "identity_check_conflict",
                f"stored={stored.state.value} received={outcome.decision.value}",
            )
        return failure(
            FailureKind.CONFLICT,
            "identity_decision_conflict",
            "A different identity decision is already recorded.",
        )
    if updated is stored:
        return Ok(stored)
    updated = with_stored_fingerprint(deps, updated)
    deps.identity_sessions.save(updated)
    deps.identity_sessions.record_attempt(updated)
    if account is not None:
        audit(
            deps,
            account,
            "system",
            f"identity_check_{updated.state.value}",
            outcome_detail(updated),
        )
        route_after_outcome(deps, account, updated)
    return Ok(updated)


def with_stored_fingerprint(
    deps: ServiceDeps, session: IdentitySession
) -> IdentitySession:
    if session.identity_fingerprint is None:
        return session
    return replace(session, identity_fingerprint=stored_fingerprint(deps, session))


def stored_fingerprint(deps: ServiceDeps, session: IdentitySession) -> str:
    key = hashlib.sha256(
        b"account-service:fingerprint:" + deps.config.app_secret
    ).digest()
    message = str(session.identity_fingerprint).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def route_after_outcome(
    deps: ServiceDeps, account: Account, session: IdentitySession
) -> None:
    duplicate = mark_identity(deps, account, session)
    account = must_get(deps, account.id)
    if account.status not in STARTABLE_STATUSES:
        return
    if duplicate:
        audit(deps, account, "system", "duplicate_identity_flagged", "provider_flag")
        move_to_human_review(deps, account, "duplicate_identity")
        return
    if session.state is IdentitySessionState.IN_REVIEW:
        move_to_human_review(deps, account, "provider_review")
        return
    if session.state is IdentitySessionState.PASSED:
        route_after_pass(deps, account, session)
        return
    if account.verification_attempts >= MAX_IDENTITY_ATTEMPTS:
        move_to_human_review(deps, account, "attempts_exhausted")


def route_after_pass(
    deps: ServiceDeps, account: Account, session: IdentitySession
) -> None:
    if session.name_match is IdentityNameMatch.MATCH:
        approve_if_identity_passed(deps, account)
        return
    if account.status is AccountStatus.VERIFICATION_PENDING:
        move_to_human_review(deps, account, "name_not_matched")


def mark_identity(
    deps: ServiceDeps, account: Account, session: IdentitySession
) -> bool:
    fingerprint = session.identity_fingerprint
    other = (
        deps.accounts.account_with_fingerprint(fingerprint)
        if fingerprint is not None
        else None
    )
    duplicate = session.duplicate_identity or (
        other is not None and other.id != account.id
    )
    if fingerprint is not None or duplicate:
        deps.accounts.set_identity_markers(
            account.id,
            fingerprint or account.identity_fingerprint,
            duplicate or account.duplicate_identity,
            deps.clock.now(),
        )
    return duplicate


def move_to_human_review(deps: ServiceDeps, account: Account, reason: str) -> None:
    if account.status not in STARTABLE_STATUSES:
        return
    deps.accounts.set_status(
        account.id,
        AccountStatus.HUMAN_REVIEW,
        f"human_review:{reason}",
        deps.clock.now(),
    )
    updated = must_get(deps, account.id)
    audit(deps, updated, "system", "verification_human_review", f"reason={reason}")


def outcome_detail(session: IdentitySession) -> str:
    document = session.document_type.value if session.document_type else "unknown"
    name_match = session.name_match.value if session.name_match else "unknown"
    reasons = ",".join(session.failure_reasons) or "none"
    return (
        f"document_type={document} name_match={name_match} "
        f"attempt={session.attempt_number} reasons={reasons}"
    )


def refresh_identity_check(
    deps: ServiceDeps, account_id: AccountId
) -> Result[IdentitySession, Failure]:
    ready = refresh_ready(deps, account_id)
    if isinstance(ready, Err):
        return ready
    current, account = ready.value
    if current.state is not IdentitySessionState.PENDING:
        return Ok(current)
    provider = deps.identity_provider
    if provider is None or current.provider_session_id is None:
        return provider_unavailable()
    fetched = provider.fetch_outcome(current.provider_session_id, account.name)
    if isinstance(fetched, Err):
        return provider_unavailable()
    if fetched.value is None:
        return Ok(current_identity_session(deps, account_id))
    return record_identity_outcome(deps, fetched.value)


def refresh_ready(
    deps: ServiceDeps, account_id: AccountId
) -> Result[tuple[IdentitySession, Account], Failure]:
    if not deps.config.identity_check_enabled:
        return identity_check_disabled()
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    return Ok((current_identity_session(deps, account_id), account))


def identity_check_disabled() -> Err[Failure]:
    return failure(
        FailureKind.FORBIDDEN,
        "identity_check_disabled",
        "Identity checks are not available yet.",
    )


def provider_unavailable() -> Err[Failure]:
    return failure(
        FailureKind.UNAVAILABLE,
        "identity_provider_unavailable",
        "Identity checks are not available yet.",
    )


def identity_label(deps: ServiceDeps, session: IdentitySession) -> str:
    if session.state is IdentitySessionState.NOT_STARTED:
        return (
            "Identity check: not started." if deps.config.identity_check_enabled else ""
        )
    labels = {
        IdentitySessionState.PENDING: "pending",
        IdentitySessionState.PASSED: "passed",
        IdentitySessionState.IN_REVIEW: "provider review",
        IdentitySessionState.FAILED: "failed",
        IdentitySessionState.EXPIRED: "expired",
    }
    return f"Identity check: {labels[session.state]} ({outcome_detail(session)})."
