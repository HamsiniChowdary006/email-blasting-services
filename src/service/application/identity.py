from dataclasses import dataclass

from mailer.domain.errors import Err, Ok, Result
from service.application.accounts import audit, failure
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.identity import (
    IdentityCheckRequest,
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
        account = deps.accounts.get(account_id)
        if account is not None:
            audit(deps, account, "system", "identity_check_expired", "state=expired")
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


def start_identity_check(
    deps: ServiceDeps, account_id: AccountId
) -> Result[StartedIdentityCheck, Failure]:
    blocked = start_blocked(deps, account_id)
    if isinstance(blocked, Err):
        return blocked
    account, current = blocked.value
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
    session = IdentitySession(
        account.id,
        started.value.provider_session_id,
        IdentitySessionState.PENDING,
        None,
        None,
        deps.clock.now(),
        started.value.expires_at,
        None,
    )
    deps.identity_sessions.save(session)
    audit(deps, account, "account", "identity_check_started", "state=pending")
    return Ok(StartedIdentityCheck(session, started.value.start_url))


def start_blocked(
    deps: ServiceDeps, account_id: AccountId
) -> Result[tuple[Account, IdentitySession], Failure]:
    if not deps.config.identity_check_enabled:
        return identity_check_disabled()
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status is not AccountStatus.PENDING_REVIEW:
        return failure(
            FailureKind.CONFLICT,
            "not_in_review",
            "Identity checks apply only to accounts in manual review.",
        )
    current = current_identity_session(deps, account.id)
    if current.state is IdentitySessionState.PENDING:
        return failure(
            FailureKind.CONFLICT,
            "identity_check_in_progress",
            "An identity check is already in progress for this account.",
        )
    if not can_start(current.state):
        return failure(
            FailureKind.CONFLICT,
            "identity_check_already_passed",
            "This account already passed its identity check.",
        )
    return Ok((account, current))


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
    deps.identity_sessions.save(updated)
    if account is not None:
        audit(
            deps,
            account,
            "system",
            f"identity_check_{updated.state.value}",
            outcome_detail(updated),
        )
    return Ok(updated)


def outcome_detail(session: IdentitySession) -> str:
    document = session.document_type.value if session.document_type else "unknown"
    name_match = session.name_match.value if session.name_match else "unknown"
    return f"document_type={document} name_match={name_match}"


def refresh_identity_check(
    deps: ServiceDeps, account_id: AccountId
) -> Result[IdentitySession, Failure]:
    ready = refresh_ready(deps, account_id)
    if isinstance(ready, Err):
        return ready
    current = ready.value
    if current.state is not IdentitySessionState.PENDING:
        return Ok(current)
    provider = deps.identity_provider
    if provider is None or current.provider_session_id is None:
        return provider_unavailable()
    fetched = provider.fetch_outcome(current.provider_session_id)
    if isinstance(fetched, Err):
        return provider_unavailable()
    if fetched.value is None:
        return Ok(current_identity_session(deps, account_id))
    return record_identity_outcome(deps, fetched.value)


def refresh_ready(
    deps: ServiceDeps, account_id: AccountId
) -> Result[IdentitySession, Failure]:
    if not deps.config.identity_check_enabled:
        return identity_check_disabled()
    if deps.accounts.get(account_id) is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    return Ok(current_identity_session(deps, account_id))


def identity_check_disabled() -> Err[Failure]:
    return failure(
        FailureKind.FORBIDDEN,
        "identity_check_disabled",
        "Identity checks are switched off; manual review applies.",
    )


def provider_unavailable() -> Err[Failure]:
    return failure(
        FailureKind.UNAVAILABLE,
        "identity_provider_unavailable",
        "Identity checks are not available yet; manual review continues.",
    )


def identity_label(deps: ServiceDeps, session: IdentitySession) -> str:
    if session.state is IdentitySessionState.NOT_STARTED:
        if not deps.config.identity_check_enabled:
            return ""
        return "Identity check: not started."
    if session.state is IdentitySessionState.PENDING:
        return "Identity check: pending."
    if session.state is IdentitySessionState.PASSED:
        return f"Identity check: passed ({outcome_detail(session)})."
    if session.state is IdentitySessionState.FAILED:
        return "Identity check: failed; manual ID review required."
    return "Identity check: expired; manual ID review required."
