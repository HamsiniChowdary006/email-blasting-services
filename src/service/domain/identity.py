from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum

from service.domain.records import AccountId


class IdentitySessionState(Enum):
    NOT_STARTED = "not_started"
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    EXPIRED = "expired"
    IN_REVIEW = "in_review"


class IdentityDecision(Enum):
    PASSED = "passed"
    FAILED = "failed"
    EXPIRED = "expired"
    IN_REVIEW = "in_review"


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
        IdentitySessionState.IN_REVIEW,
    }
)

MAX_IDENTITY_ATTEMPTS = 3

STATE_FOR_DECISION = {
    IdentityDecision.PASSED: IdentitySessionState.PASSED,
    IdentityDecision.FAILED: IdentitySessionState.FAILED,
    IdentityDecision.EXPIRED: IdentitySessionState.EXPIRED,
    IdentityDecision.IN_REVIEW: IdentitySessionState.IN_REVIEW,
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
    attempt_number: int = 0
    failure_reasons: tuple[str, ...] = ()
    duplicate_identity: bool = False
    identity_fingerprint: str | None = field(default=None, repr=False)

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
    failure_reasons: tuple[str, ...] = ()
    duplicate_identity: bool = False
    identity_fingerprint: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class IdentityAttempt:
    account_id: AccountId
    attempt_number: int
    provider_session_id: str
    state: IdentitySessionState
    failure_reasons: tuple[str, ...]
    duplicate_identity: bool
    created_at: datetime
    decided_at: datetime | None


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
            failure_reasons=outcome.failure_reasons,
            duplicate_identity=outcome.duplicate_identity,
            identity_fingerprint=outcome.identity_fingerprint,
        )
    return replace(
        session,
        state=decided_state,
        document_type=outcome.document_type,
        name_match=outcome.name_match,
        decided_at=outcome.decided_at,
        failure_reasons=outcome.failure_reasons,
        duplicate_identity=outcome.duplicate_identity,
        identity_fingerprint=outcome.identity_fingerprint,
    )


def decided_after_expiry(session: IdentitySession, outcome: IdentityOutcome) -> bool:
    return session.expires_at is not None and outcome.decided_at >= session.expires_at
