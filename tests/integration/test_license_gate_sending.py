from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from tests.fakes.account_service import FakeAccountService
from tests.fakes.sending import (
    SendingEnv,
    add_scheduled_campaign,
    campaign_recipients,
    emails,
    make_sending_env,
)
from tests.fakes.user_config import FakeSecretStore, sample_user_config

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.application.sending import tick
from mailer.domain.account import AccountStatus, SignupDetails
from mailer.domain.errors import Ok, Result, SendError
from mailer.domain.ports import LicenseStatus, OutgoingMessage
from mailer.domain.states import RecipientStatus
from mailer.domain.values import ProviderMessageId
from mailer.infra.system.license import GatedLicenseProvider
from mailer.infra.system.license_token import Ed25519LicenseVerifier

TWO = 2
DETAILS = SignupDetails(
    "Ada Owner",
    "Acme Claims",
    "ada@acme.test",
    "acme.test",
    "Send claim updates.",
)


class SuspendingGateway:
    def __init__(self, env: SendingEnv, service: FakeAccountService) -> None:
        self._env = env
        self._service = service
        self.sent = 0

    def send(self, message: OutgoingMessage) -> Result[ProviderMessageId, SendError]:
        result = self._env.gateway.send(message)
        self.sent += 1
        self._service.profile = replace(
            self._service.profile, status=AccountStatus.SUSPENDED
        )
        self._env.clock.value += timedelta(minutes=16)
        return result


def gate_env(
    tmp_path: Path,
) -> tuple[SendingEnv, FakeAccountService, AccountGateService]:
    env = make_sending_env(tmp_path)
    env.user_config.config = sample_user_config(
        business_domain="acme.test",
        from_address="hello@send.acme.test",
        reply_to_address="ada@acme.test",
    )
    service = FakeAccountService(env.clock)
    gate = AccountGateService(
        AccountGateDeps(service, FakeSecretStore(), env.clock, Ed25519LicenseVerifier())
    )
    provider = GatedLicenseProvider(env.deps.runtime.license_provider, gate)
    runtime = replace(env.deps.runtime, license_provider=provider)
    env.deps = replace(env.deps, runtime=runtime)
    return env, service, gate


def approve(gate: AccountGateService) -> None:
    assert isinstance(gate.signup(DETAILS), Ok)
    assert isinstance(gate.verify_code("123456"), Ok)


def test_no_license_blocks_sending_and_keeps_recipients_scheduled(
    tmp_path: Path,
) -> None:
    env, _service, _gate = gate_env(tmp_path)
    campaign_id = add_scheduled_campaign(env, emails(3), env.clock.now())
    report = tick(env.deps)
    assert report.idle_reason == "license_suspended"
    assert report.sent == 0
    assert env.gateway.messages == []
    rows = campaign_recipients(env, campaign_id)
    assert {row.status for row in rows} == {RecipientStatus.SCHEDULED}
    env.database.close()


def test_valid_license_sends_then_expiry_blocks(tmp_path: Path) -> None:
    env, service, gate = gate_env(tmp_path)
    approve(gate)
    campaign_id = add_scheduled_campaign(env, emails(2), env.clock.now())
    report = tick(env.deps)
    assert report.sent == TWO
    service.unreachable = True
    env.clock.value += timedelta(hours=49)
    add_scheduled_campaign(env, emails(1), env.clock.now())
    blocked = tick(env.deps)
    assert blocked.idle_reason == "license_suspended"
    assert blocked.sent == 0
    rows = campaign_recipients(env, campaign_id)
    assert {row.status for row in rows} == {RecipientStatus.SENT}
    env.database.close()


def test_sender_domain_mismatch_blocks_sending(tmp_path: Path) -> None:
    env, _service, gate = gate_env(tmp_path)
    approve(gate)
    env.user_config.config = sample_user_config()
    add_scheduled_campaign(env, emails(1), env.clock.now())
    report = tick(env.deps)
    assert report.idle_reason == "license_domain_mismatch"
    assert report.sent == 0
    assert env.gateway.messages == []
    env.database.close()


def test_suspension_mid_batch_releases_remaining_claims(tmp_path: Path) -> None:
    env, service, gate = gate_env(tmp_path)
    approve(gate)
    gateway = SuspendingGateway(env, service)
    runtime = replace(env.deps.runtime, gateway=gateway)
    env.deps = replace(env.deps, runtime=runtime)
    campaign_id = add_scheduled_campaign(env, emails(3), env.clock.now())
    report = tick(env.deps)
    assert report.sent == 1
    assert report.released == TWO
    assert report.idle_reason == "license_suspended"
    rows = campaign_recipients(env, campaign_id)
    statuses = [row.status for row in rows]
    assert statuses.count(RecipientStatus.SENT) == 1
    assert statuses.count(RecipientStatus.SCHEDULED) == TWO
    assert RecipientStatus.NEEDS_REVIEW not in statuses
    assert gate.state().kind.value == "suspended"
    env.database.close()


def test_local_suspend_still_blocks_with_valid_license(tmp_path: Path) -> None:
    env, _service, gate = gate_env(tmp_path)
    approve(gate)
    env.app_state.set_license(LicenseStatus.SUSPENDED, "local", env.clock.now())
    add_scheduled_campaign(env, emails(1), env.clock.now())
    report = tick(env.deps)
    assert report.idle_reason == "license_suspended"
    assert report.sent == 0
    env.database.close()
