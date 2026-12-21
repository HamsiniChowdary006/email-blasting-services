from typing import Sequence, cast

from mailer.application.campaigns_types import CampaignDeps
from mailer.domain.errors import Err
from mailer.domain.ports import IdentityChecker
from mailer.domain.records import Recipient
from mailer.domain.sandbox import (
    SANDBOX_TEST_RECIPIENT_CAP,
    SandboxDecision,
    SandboxMode,
    sandbox_decision,
)
from mailer.domain.values import EmailAddress


def campaign_sandbox_decision(
    deps: CampaignDeps, pending: Sequence[Recipient]
) -> SandboxDecision:
    checker = cast(IdentityChecker, deps.sending_deps.runtime.gateway)
    account = checker.account_status()
    if isinstance(account, Err):
        return sandbox_decision(None, (), {})
    recipients = tuple(row.email for row in pending)
    if (
        account.value.production_access
        or account.value.is_fake
        or len(recipients) > SANDBOX_TEST_RECIPIENT_CAP
    ):
        return sandbox_decision(account.value, recipients, {})
    verified: dict[EmailAddress, bool] = {}
    for address in recipients:
        check = checker.identity_status(address)
        verified[address] = (
            not isinstance(check, Err) and check.value.verified_for_sending
        )
    return sandbox_decision(account.value, recipients, verified)


def sandbox_blocked(decision: SandboxDecision) -> bool:
    return decision.mode is SandboxMode.BLOCKED
