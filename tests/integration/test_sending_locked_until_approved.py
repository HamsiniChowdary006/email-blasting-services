from dataclasses import replace
from pathlib import Path

import pytest
from tests.fakes.account_service import FakeAccountService
from tests.fakes.campaigns import make_campaign_env
from tests.fakes.repositories import FakeAuditRepository, FakeTransactions
from tests.fakes.sending import add_scheduled_campaign, emails, make_sending_env
from tests.fakes.ses_setup import FakeSesSetup, FakeSesWizardRepository
from tests.fakes.system import FakeClock, FakeLicenseProvider
from tests.fakes.user_config import (
    FakeSecretStore,
    FakeUserConfigRepository,
    sample_user_config,
)

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.application.campaigns import schedule_campaign, upload_list
from mailer.application.campaigns_types import CampaignFailureKind
from mailer.application.sending import tick
from mailer.application.ses_wizard import SesWizardDeps, SesWizardService
from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.domain.account import AccountStatus, SignupDetails
from mailer.domain.errors import Err, Ok
from mailer.domain.records import CampaignStatus, LicenseStatus
from mailer.infra.system.license import GatedLicenseProvider
from mailer.infra.system.license_token import Ed25519LicenseVerifier

DETAILS = SignupDetails(
    "Ada Owner",
    "Acme Claims",
    "ada@acme.test",
    "acme.test",
    "Send claim updates.",
)


@pytest.mark.parametrize(
    "evaluation_status",
    [
        AccountStatus.PENDING_REVIEW,
        AccountStatus.REJECTED,
        AccountStatus.SUSPENDED,
    ],
)
def test_unapproved_account_cannot_send(
    tmp_path: Path, evaluation_status: AccountStatus
) -> None:
    env = make_sending_env(tmp_path)
    env.user_config.config = sample_user_config(
        business_domain="acme.test",
        from_address="hello@send.acme.test",
        reply_to_address="ada@acme.test",
    )
    service = FakeAccountService(env.clock)
    service.evaluation_status = evaluation_status
    gate = AccountGateService(
        AccountGateDeps(service, FakeSecretStore(), env.clock, Ed25519LicenseVerifier())
    )
    provider = GatedLicenseProvider(env.deps.runtime.license_provider, gate)
    env.deps = replace(
        env.deps, runtime=replace(env.deps.runtime, license_provider=provider)
    )
    assert isinstance(gate.signup(DETAILS), Ok)
    assert isinstance(gate.verify_code("123456"), Ok)
    assert gate.state().can_send is False
    add_scheduled_campaign(env, emails(2), env.clock.now())

    report = tick(env.deps)

    assert report.sent == 0
    assert report.idle_reason == "license_suspended"
    assert env.gateway.messages == []
    env.database.close()


def test_unapproved_account_cannot_queue_campaign() -> None:
    env = make_campaign_env()
    provider = FakeLicenseProvider(LicenseStatus.SUSPENDED)
    sending = replace(
        env.deps.sending_deps,
        runtime=replace(env.deps.sending_deps.runtime, license_provider=provider),
    )
    deps = replace(env.deps, sending_deps=sending)
    upload = upload_list(deps, "list.csv", b"data")
    assert isinstance(upload, Ok)

    result = schedule_campaign(deps, upload.value.campaign.id)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.NOT_APPROVED
    campaign = env.campaigns.get(upload.value.campaign.id)
    assert campaign is not None
    assert campaign.status is CampaignStatus.DRAFT


def test_unapproved_account_cannot_run_simulator_test(tmp_path: Path) -> None:
    sending_env = make_sending_env(tmp_path)
    sending_env.app_state.set_license(
        LicenseStatus.SUSPENDED, "pending_review", sending_env.clock.now()
    )
    clock = FakeClock(sending_env.clock.now())
    audit = FakeAuditRepository()
    user_config = UserConfigService(
        UserConfigDeps(
            FakeUserConfigRepository(sample_user_config()),
            FakeSecretStore(),
            audit,
            FakeTransactions(),
            clock,
        )
    )
    service = SesWizardService(
        SesWizardDeps(
            repository=FakeSesWizardRepository(),
            setup=FakeSesSetup(),
            user_config=user_config,
            sending=sending_env.deps,
            audit=audit,
            transactions=FakeTransactions(),
            clock=clock,
        )
    )

    result = service.run_simulator()

    assert isinstance(result, Err)
    assert result.error.code == "VerificationNotApproved"
    assert sending_env.gateway.messages == []
    sending_env.database.close()
