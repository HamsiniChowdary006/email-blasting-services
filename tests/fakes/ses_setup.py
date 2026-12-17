from datetime import datetime

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ses_setup import (
    SesAccountSnapshot,
    SesIdentitySnapshot,
    SesWizardState,
)

NOT_FOUND = SendError(
    ErrorClass.CONFIGURATION, "NotFoundException", "Identity not found."
)
ACCESS_DENIED = SendError(
    ErrorClass.CONFIGURATION, "AccessDeniedException", "Access denied."
)
THROTTLED = SendError(ErrorClass.TRANSIENT, "TooManyRequestsException", "Slow down.")


def identity_snapshot(
    identity: str,
    verified: bool = True,
    verification_status: str = "SUCCESS",
    dkim_status: str = "SUCCESS",
    tokens: tuple[str, ...] = ("token-one", "token-two", "token-three"),
) -> SesIdentitySnapshot:
    return SesIdentitySnapshot(
        identity=identity,
        verified_for_sending=verified,
        verification_status=verification_status,
        dkim_status=dkim_status,
        dkim_tokens=tokens,
        dkim_hosted_zone="dkim.amazonses.com",
    )


def account_snapshot(
    production: bool = True,
    sending_enabled: bool = True,
    enforcement_status: str = "HEALTHY",
    max_24_hour_send: float | None = 50000.0,
    max_send_rate: float | None = 14.0,
) -> SesAccountSnapshot:
    return SesAccountSnapshot(
        production_access=production,
        sending_enabled=sending_enabled,
        enforcement_status=enforcement_status,
        max_24_hour_send=max_24_hour_send,
        max_send_rate=max_send_rate,
        sent_last_24_hours=12.0,
    )


class FakeSesSetup:
    is_fake = True

    def __init__(self) -> None:
        self.identities: dict[str, Result[SesIdentitySnapshot, SendError]] = {}
        self.account: Result[SesAccountSnapshot, SendError] = Ok(account_snapshot())
        self.identity_requests: list[str] = []
        self.account_requests = 0

    def set_identity(
        self, identity: str, result: Result[SesIdentitySnapshot, SendError]
    ) -> None:
        self.identities[identity] = result

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]:
        self.identity_requests.append(identity)
        return self.identities.get(identity, Ok(identity_snapshot(identity)))

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]:
        self.account_requests += 1
        return self.account


class FakeSesWizardRepository:
    def __init__(self, state: SesWizardState | None = None) -> None:
        self.state = state if state is not None else SesWizardState()
        self.saved_at: datetime | None = None

    def get(self) -> SesWizardState:
        return self.state

    def save(self, state: SesWizardState, now: datetime) -> None:
        self.state = state
        self.saved_at = now


def err(error: SendError) -> Err[SendError]:
    return Err(error)
