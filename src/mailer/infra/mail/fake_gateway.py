from collections import deque
from enum import Enum
from typing import Sequence

from mailer.domain.errors import Err, Ok, Result, SendError
from mailer.domain.ports import AccountCheck, IdentityCheck, OutgoingMessage
from mailer.domain.ses_setup import SesAccountSnapshot, SesIdentitySnapshot
from mailer.domain.values import EmailAddress, ProviderMessageId


class FakeGatewayCrash(Exception):
    pass


class CrashPoint(Enum):
    BEFORE_DELIVERY = "before_delivery"
    AFTER_DELIVERY = "after_delivery"


ProgrammedOutcome = Result[ProviderMessageId, SendError] | CrashPoint


class FakeMailGateway:
    @property
    def is_fake(self) -> bool:
        return True

    def __init__(
        self,
        outcomes: Sequence[Result[ProviderMessageId, SendError]] = (),
        default_result: Result[ProviderMessageId, SendError] | None = None,
    ) -> None:
        self.messages: list[OutgoingMessage] = []
        self._delivered: list[OutgoingMessage] = []
        self._outcomes: deque[ProgrammedOutcome] = deque(outcomes)
        self._recipient_errors: dict[EmailAddress, SendError] = {}
        self._default_result = default_result
        self._next_number = 1

    @property
    def sent_messages(self) -> tuple[OutgoingMessage, ...]:
        return tuple(self._delivered)

    def program(self, outcomes: Sequence[Result[ProviderMessageId, SendError]]) -> None:
        self._outcomes.extend(outcomes)

    def fail_next(self, error: SendError) -> None:
        self._outcomes.append(Err(error))

    def fail_for(self, recipient: EmailAddress, error: SendError) -> None:
        self._recipient_errors[recipient] = error

    def crash_next(self) -> None:
        self._outcomes.append(CrashPoint.BEFORE_DELIVERY)

    def crash_after_delivery_next(self) -> None:
        self._outcomes.append(CrashPoint.AFTER_DELIVERY)

    def identity_status(
        self, address: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]:
        return Ok(IdentityCheck(str(address), True, "SUCCESS", "SUCCESS", True))

    def account_status(self) -> Result[AccountCheck, SendError]:
        return Ok(AccountCheck(True, True, "HEALTHY", True))

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]:
        return Ok(
            SesIdentitySnapshot(
                identity=identity,
                verified_for_sending=True,
                verification_status="SUCCESS",
                dkim_status="SUCCESS",
                dkim_tokens=("fake-token-1", "fake-token-2", "fake-token-3"),
                dkim_hosted_zone="dkim.amazonses.com",
                is_fake=True,
            )
        )

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]:
        return Ok(
            SesAccountSnapshot(
                production_access=True,
                sending_enabled=True,
                enforcement_status="HEALTHY",
                max_24_hour_send=50000.0,
                max_send_rate=14.0,
                sent_last_24_hours=0.0,
                is_fake=True,
            )
        )

    def send(self, message: OutgoingMessage) -> Result[ProviderMessageId, SendError]:
        self.messages.append(message)
        recipient_error = self._recipient_errors.get(message.to)
        if recipient_error is not None:
            return Err(recipient_error)
        if self._outcomes:
            return self._programmed_result(message, self._outcomes.popleft())
        return self._default_outcome(message)

    def _programmed_result(
        self, message: OutgoingMessage, outcome: ProgrammedOutcome
    ) -> Result[ProviderMessageId, SendError]:
        if outcome is CrashPoint.BEFORE_DELIVERY:
            raise FakeGatewayCrash("Simulated crash before delivery.")
        if outcome is CrashPoint.AFTER_DELIVERY:
            self._delivered.append(message)
            raise FakeGatewayCrash("Simulated crash after delivery.")
        if isinstance(outcome, Ok):
            self._delivered.append(message)
        return outcome

    def _default_outcome(
        self, message: OutgoingMessage
    ) -> Result[ProviderMessageId, SendError]:
        if self._default_result is not None:
            if isinstance(self._default_result, Ok):
                self._delivered.append(message)
            return self._default_result
        self._delivered.append(message)
        provider_id = ProviderMessageId(f"fake-{self._next_number:06d}")
        self._next_number += 1
        return Ok(provider_id)
