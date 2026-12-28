from dataclasses import replace

from tests.fakes.campaigns import CampaignEnvOptions, make_campaign_env

from mailer.application.campaigns import review, schedule_campaign, upload_list
from mailer.application.campaigns_types import CampaignDeps, CampaignFailureKind
from mailer.domain.errors import Err, Ok, Result, SendError
from mailer.domain.ports import AccountCheck, IdentityCheck
from mailer.domain.sandbox import (
    SANDBOX_TEST_RECIPIENT_CAP,
    SandboxMode,
    sandbox_decision,
)
from mailer.domain.values import EmailAddress
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.web import messages

HER = EmailAddress("hamsini@example.com")
FRIEND = EmailAddress("friend@example.com")
STRANGER = EmailAddress("stranger@example.com")


def sandbox_account() -> AccountCheck:
    return AccountCheck(False, True, "HEALTHY", False)


class SandboxGateway(FakeMailGateway):
    def __init__(self, verified: set[EmailAddress]) -> None:
        super().__init__()
        self.verified = verified

    def identity_status(
        self, address: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]:
        ok = address in self.verified
        status = "SUCCESS" if ok else "PENDING"
        return Ok(IdentityCheck(str(address), ok, status, status, False))

    def account_status(self) -> Result[AccountCheck, SendError]:
        return Ok(sandbox_account())


def deps_with_gateway(gateway: SandboxGateway, rows: int = 2) -> CampaignDeps:
    data = tuple(
        (str(address), "T", "", "", "") for address in (HER, FRIEND, STRANGER)[:rows]
    )
    env = make_campaign_env(CampaignEnvOptions(rows=data))
    runtime = replace(env.sending.runtime, gateway=gateway)
    sending = replace(env.sending, runtime=runtime)
    return replace(env.deps, sending_deps=sending)


def test_sandbox_allows_verified_recipients_within_cap() -> None:
    decision = sandbox_decision(
        sandbox_account(), (HER, FRIEND), {HER: True, FRIEND: True}
    )
    assert decision.mode is SandboxMode.SANDBOX_TEST
    assert decision.allowed and decision.is_test_mode


def test_sandbox_blocks_unverified_recipient() -> None:
    decision = sandbox_decision(
        sandbox_account(), (HER, STRANGER), {HER: True, STRANGER: False}
    )
    assert decision.mode is SandboxMode.BLOCKED
    assert decision.reason == "sandbox_unverified"
    assert decision.unverified_count == 1


def test_sandbox_cannot_bypass_production_access_for_large_list() -> None:
    recipients = tuple(
        EmailAddress(f"user{index}@example.com")
        for index in range(SANDBOX_TEST_RECIPIENT_CAP + 1)
    )
    verified = {address: True for address in recipients}
    decision = sandbox_decision(sandbox_account(), recipients, verified)
    assert decision.mode is SandboxMode.BLOCKED
    assert decision.reason == "sandbox_too_many"


def test_production_access_and_fake_gateway_unchanged() -> None:
    production = AccountCheck(True, True, "HEALTHY", False)
    assert sandbox_decision(production, (STRANGER,), {}).mode is SandboxMode.PRODUCTION
    fake = AccountCheck(True, True, "HEALTHY", True)
    assert sandbox_decision(fake, (STRANGER,), {}).mode is SandboxMode.PRODUCTION


def test_unknown_account_and_disabled_sending_stay_locked() -> None:
    assert sandbox_decision(None, (HER,), {HER: True}).allowed is False
    disabled = AccountCheck(False, False, "PAUSED", False)
    decision = sandbox_decision(disabled, (HER,), {HER: True})
    assert decision.allowed is False
    assert decision.reason == "sending_disabled"


def test_schedule_in_sandbox_test_mode_for_verified_inboxes() -> None:
    deps = deps_with_gateway(SandboxGateway({HER, FRIEND}))
    upload = upload_list(deps, "test.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id
    reviewed = review(deps, campaign_id)
    assert isinstance(reviewed, Ok)
    assert reviewed.value.sandbox_test_mode is True
    result = schedule_campaign(deps, campaign_id)
    assert isinstance(result, Ok)


def test_schedule_blocked_when_friend_inbox_not_verified() -> None:
    deps = deps_with_gateway(SandboxGateway({HER}))
    upload = upload_list(deps, "test.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id
    reviewed = review(deps, campaign_id)
    assert isinstance(reviewed, Ok)
    assert reviewed.value.sandbox_block_reason == "sandbox_unverified"
    result = schedule_campaign(deps, campaign_id)
    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.SANDBOX_BLOCKED
    assert result.error.count == 1


def test_sandbox_copy_is_plain_english_and_labelled_test_mode() -> None:
    assert "Sandbox test mode" in messages.SANDBOX_TEST_BANNER
    assert "verified addresses only" in messages.SANDBOX_TEST_BANNER
    assert "production access" in messages.sandbox_block_text("sandbox_unverified")
    assert "10 recipients" in messages.sandbox_block_text("sandbox_too_many")
    status = messages.status_text("sending_approved", "sandbox")
    assert "Test sends to verified addresses only" in status[0]
