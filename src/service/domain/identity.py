from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from service.domain.records import AccountId


class IdentitySessionState(Enum):
    NOT_STARTED = "not_started"
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    EXPIRED = "expired"


class IdentityDecision(Enum):
    PASSED = "passed"
    FAILED = "failed"
    EXPIRED = "expired"


class IdentityDocumentType(Enum):
    PASSPORT = "passport"
    NATIONAL_ID = "national_id"
    DRIVING_LICENCE = "driving_licence"
    RESIDENCE_PERMIT = "residence_permit"
    UNKNOWN = "unknown"


class IdentityNameMatch(Enum):
    MATCH = "match"
    MISMATCH = "mismatch"
    UNKNOWN = "unknown"


TERMINAL_STATES = frozenset(
    {
        IdentitySessionState.PASSED,
        IdentitySessionState.FAILED,
        IdentitySessionState.EXPIRED,
    }
)

STATE_FOR_DECISION = {
    IdentityDecision.PASSED: IdentitySessionState.PASSED,
    IdentityDecision.FAILED: IdentitySessionState.FAILED,
    IdentityDecision.EXPIRED: IdentitySessionState.EXPIRED,
}


@dataclass(frozen=True)
class IdentitySession:
    account_id: AccountId
    provider_session_id: str | None
    state: IdentitySessionState
    document_type: IdentityDocumentType | None
    name_match: IdentityNameMatch | None
    created_at: datetime | None
    expires_at: datetime | None
    decided_at: datetime | None

    @classmethod
    def not_started(cls, account_id: AccountId) -> "IdentitySession":
        return cls(
            account_id,
            None,
            IdentitySessionState.NOT_STARTED,
            None,
            None,
            None,
            None,
            None,
        )


@dataclass(frozen=True)
class IdentityCheckRequest:
    account_id: AccountId
    expected_name: str


@dataclass(frozen=True)
class StartedIdentitySession:
    provider_session_id: str
    start_url: str
    expires_at: datetime


@dataclass(frozen=True)
class IdentityOutcome:
    provider_session_id: str
    decision: IdentityDecision
    document_type: IdentityDocumentType | None
    name_match: IdentityNameMatch | None
    decided_at: datetime


@dataclass(frozen=True)
class IdentityProviderError:
    code: str
    message: str


def can_start(state: IdentitySessionState) -> bool:
    return state in (
        IdentitySessionState.NOT_STARTED,
        IdentitySessionState.FAILED,
        IdentitySessionState.EXPIRED,
    )


def person_half_satisfied(session: IdentitySession) -> bool:
    return (
        session.state is IdentitySessionState.PASSED
        and session.name_match is IdentityNameMatch.MATCH
    )


def expire_if_stale(session: IdentitySession, now: datetime) -> IdentitySession:
    if session.state is not IdentitySessionState.PENDING:
        return session
    if session.expires_at is None or now < session.expires_at:
        return session
    return replace(
        session,
        state=IdentitySessionState.EXPIRED,
        decided_at=session.expires_at,
    )


def apply_outcome(
    session: IdentitySession, outcome: IdentityOutcome
) -> IdentitySession | None:
    decided_state = STATE_FOR_DECISION[outcome.decision]
    if session.state in TERMINAL_STATES:
        return session if session.state is decided_state else None
    if session.state is not IdentitySessionState.PENDING:
        return None
    if outcome.decision is IdentityDecision.EXPIRED or decided_after_expiry(
        session, outcome
    ):
        return replace(
            session,
            state=IdentitySessionState.EXPIRED,
            decided_at=session.expires_at,
        )
    return replace(
        session,
        state=decided_state,
        document_type=outcome.document_type,
        name_match=outcome.name_match,
        decided_at=outcome.decided_at,
    )


def decided_after_expiry(session: IdentitySession, outcome: IdentityOutcome) -> bool:
    return session.expires_at is not None and outcome.decided_at >= session.expires_at
