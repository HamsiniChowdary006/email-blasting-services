from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Sequence

from mailer.domain.ports import AccountCheck
from mailer.domain.values import EmailAddress

SANDBOX_TEST_RECIPIENT_CAP = 10


class SandboxMode(Enum):
    PRODUCTION = "production"
    SANDBOX_TEST = "sandbox_test"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class SandboxDecision:
    mode: SandboxMode
    reason: str = ""
    unverified_count: int = 0

    @property
    def allowed(self) -> bool:
        return self.mode is not SandboxMode.BLOCKED

    @property
    def is_test_mode(self) -> bool:
        return self.mode is SandboxMode.SANDBOX_TEST


def sandbox_decision(
    account: AccountCheck | None,
    recipients: Sequence[EmailAddress],
    verified: Mapping[EmailAddress, bool],
) -> SandboxDecision:
    """Sandbox allows a capped test send to verified identities only."""
    if account is None:
        return SandboxDecision(SandboxMode.BLOCKED, "account_unknown")
    if not account.sending_enabled and not account.is_fake:
        return SandboxDecision(SandboxMode.BLOCKED, "sending_disabled")
    if account.production_access or account.is_fake:
        return SandboxDecision(SandboxMode.PRODUCTION)
    if len(recipients) > SANDBOX_TEST_RECIPIENT_CAP:
        return SandboxDecision(SandboxMode.BLOCKED, "sandbox_too_many")
    unverified = [address for address in recipients if not verified.get(address, False)]
    if unverified:
        return SandboxDecision(
            SandboxMode.BLOCKED, "sandbox_unverified", len(unverified)
        )
    return SandboxDecision(SandboxMode.SANDBOX_TEST)
