from dataclasses import dataclass, field
from datetime import timedelta

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import Clock
from service.domain.identity import (
    IdentityCheckRequest,
    IdentityDecision,
    IdentityDocumentType,
    IdentityNameMatch,
    IdentityOutcome,
    IdentityProviderError,
    StartedIdentitySession,
)

DEFAULT_TTL_MINUTES = 60


@dataclass(frozen=True)
class ScriptedIdentityDetails:
    document_type: IdentityDocumentType | None = IdentityDocumentType.PASSPORT
    name_match: IdentityNameMatch | None = IdentityNameMatch.MATCH
    failure_reasons: tuple[str, ...] = ()
    duplicate_identity: bool = False
    identity_fingerprint: str | None = field(default=None, repr=False)


class FakeIdentityProvider:
    def __init__(self, clock: Clock, ttl_minutes: int = DEFAULT_TTL_MINUTES) -> None:
        self.clock = clock
        self.ttl = timedelta(minutes=ttl_minutes)
        self.requests: list[IdentityCheckRequest] = []
        self.outcomes: dict[str, IdentityOutcome] = {}
        self.start_error: IdentityProviderError | None = None
        self.fetch_error: IdentityProviderError | None = None
        self.counter = 0

    def start_session(
        self, request: IdentityCheckRequest
    ) -> Result[StartedIdentitySession, IdentityProviderError]:
        if self.start_error is not None:
            return Err(self.start_error)
        self.requests.append(request)
        self.counter += 1
        session_id = f"fake-identity-session-{self.counter}"
        return Ok(
            StartedIdentitySession(
                session_id,
                f"https://identity.example.invalid/session/{self.counter}",
                self.clock.now() + self.ttl,
            )
        )

    def fetch_outcome(
        self, provider_session_id: str, expected_name: str = ""
    ) -> Result[IdentityOutcome | None, IdentityProviderError]:
        if self.fetch_error is not None:
            return Err(self.fetch_error)
        return Ok(self.outcomes.get(provider_session_id))

    def script_outcome(
        self,
        provider_session_id: str,
        decision: IdentityDecision,
        details: ScriptedIdentityDetails | None = None,
    ) -> IdentityOutcome:
        scripted = details or ScriptedIdentityDetails()
        outcome = IdentityOutcome(
            provider_session_id,
            decision,
            scripted.document_type,
            scripted.name_match,
            self.clock.now(),
            scripted.failure_reasons,
            scripted.duplicate_identity,
            scripted.identity_fingerprint,
        )
        self.outcomes[provider_session_id] = outcome
        return outcome
