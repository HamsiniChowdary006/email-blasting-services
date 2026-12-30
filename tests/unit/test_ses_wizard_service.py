from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tests.fakes.repositories import FakeAuditRepository, FakeTransactions
from tests.fakes.sending import make_sending_env
from tests.fakes.ses_setup import (
    NOT_FOUND,
    FakeSesSetup,
    FakeSesWizardRepository,
    account_snapshot,
    identity_snapshot,
)
from tests.fakes.system import FakeClock
from tests.fakes.user_config import (
    FakeSecretStore,
    FakeUserConfigRepository,
    sample_user_config,
)

from mailer.application.ses_wizard import SesWizardDeps, SesWizardService
from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.domain.errors import Err, ErrorClass, Ok, SendError
from mailer.domain.records import LicenseStatus
from mailer.domain.ses_setup import SesWizardState, StepState, WizardStep
from mailer.domain.values import EmailAddress
from mailer.infra.mail.fake_gateway import FakeMailGateway

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
SIGN_IN = EmailAddress("client@example.com")
ACCESS_KEY = "AKIAEXAMPLE1234567"
CANARY_SECRET = "canarysec"
SANDBOX_QUOTA = 200.0


@dataclass
class WizardEnv:
    service: SesWizardService
    setup: FakeSesSetup
    repository: FakeSesWizardRepository
    user_config: UserConfigService
    secret_store: FakeSecretStore
    audit: FakeAuditRepository
    gateway: FakeMailGateway


def make_env(
    tmp_path: Path,
    state: SesWizardState | None = None,
    with_config: bool = True,
    license_status: LicenseStatus = LicenseStatus.ACTIVE,
) -> WizardEnv:
    sending = make_sending_env(tmp_path)
    sending.app_state.set_license(license_status, None, NOW)
    clock = FakeClock(NOW)
    audit = FakeAuditRepository()
    secret_store = FakeSecretStore()
    config_repository = FakeUserConfigRepository(
        sample_user_config(daily_cap="250") if with_config else None
    )
    user_config = UserConfigService(
        UserConfigDeps(
            config_repository, secret_store, audit, FakeTransactions(), clock
        )
    )
    setup = FakeSesSetup()
    repository = FakeSesWizardRepository(state)
    service = SesWizardService(
        SesWizardDeps(
            repository=repository,
            setup=setup,
            user_config=user_config,
            sending=sending.deps,
            audit=audit,
            transactions=FakeTransactions(),
            clock=clock,
        )
    )
    return WizardEnv(
        service, setup, repository, user_config, secret_store, audit, sending.gateway
    )


def test_view_derives_completion_from_live_checks(tmp_path: Path) -> None:
    env = make_env(
        tmp_path,
        SesWizardState(
            current_step=3,
            region="us-east-1",
            sending_subdomain="send.example.com",
            test_inbox="tester@example.org",
        ),
    )
    env.setup.set_identity("send.example.com", Err(NOT_FOUND))
    env.setup.account = Ok(account_snapshot(production=False, max_24_hour_send=200.0))

    view = env.service.view(SIGN_IN)

    by_step = {item.step: item for item in view.assessments}
    assert by_step[WizardStep.SUBDOMAIN].detail == "identity_not_found"
    assert by_step[WizardStep.PRODUCTION].detail == "sandbox_not_requested"
    assert view.account is not None and isinstance(view.account, Ok)
    assert view.account.value.max_24_hour_send == SANDBOX_QUOTA
    assert env.setup.identity_requests == [
        "send.example.com",
        "client@example.com",
        "tester@example.org",
    ]
    assert "250 messages per day" in view.production_text
    assert view.dns_records[0].is_placeholder is True


def test_view_without_config_skips_live_checks(tmp_path: Path) -> None:
    env = make_env(tmp_path, with_config=False)

    view = env.service.view(SIGN_IN)

    assert env.setup.identity_requests == []
    assert env.setup.account_requests == 0
    assert view.config is None
    assert view.production_text == ""


def test_save_region_updates_wizard_and_user_config(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    result = env.service.save_region("ap-south-1")

    assert isinstance(result, Ok)
    assert env.repository.state.region == "ap-south-1"
    assert env.repository.state.current_step == WizardStep(2).value
    config = env.user_config.current()
    assert config is not None and config.ses_region.value == "ap-south-1"
    assert isinstance(env.service.save_region("not a region"), Err)
    assert env.repository.state.region == "ap-south-1"


def test_save_subdomain_validates_against_from_address(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    assert isinstance(env.service.save_subdomain("other.example.org"), Err)
    assert isinstance(env.service.save_subdomain("Send.Example.COM"), Ok)
    assert env.repository.state.sending_subdomain == "send.example.com"
    assert env.repository.state.current_step == WizardStep(3).value


def test_save_test_inbox_rejects_simulator_and_invalid(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    assert isinstance(
        env.service.save_test_inbox("success@simulator.amazonses.com"), Err
    )
    assert isinstance(env.service.save_test_inbox("not-an-email"), Err)
    assert isinstance(env.service.save_test_inbox("Tester@Example.org"), Ok)
    assert env.repository.state.test_inbox == "tester@example.org"
    assert env.repository.state.current_step == WizardStep(4).value


def test_mark_production_requested_persists_and_resumes(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    result = env.service.save_production("https://example.com", True)

    assert isinstance(result, Ok)
    assert env.repository.state.website_url == "https://example.com"
    assert env.repository.state.production_requested_at == NOW
    assert env.repository.state.current_step == WizardStep(5).value
    assert isinstance(env.service.save_production("example.com", True), Err)


def test_save_credentials_writes_through_user_config_and_secret_store(
    tmp_path: Path,
) -> None:
    env = make_env(
        tmp_path,
        SesWizardState(region="eu-west-1", sending_subdomain="send.example.com"),
    )

    result = env.service.save_credentials(ACCESS_KEY, CANARY_SECRET)

    assert isinstance(result, Ok)
    config = env.user_config.current()
    assert config is not None
    assert config.ses_region.value == "eu-west-1"
    assert config.ses_access_key_id is not None
    assert config.ses_access_key_id.value == ACCESS_KEY
    assert env.user_config.secret_stored() is True
    assert env.repository.state.current_step == WizardStep(6).value
    assert all(CANARY_SECRET not in str(entry.detail) for entry in env.audit.entries)
    assert CANARY_SECRET not in repr(env.repository.state)


def test_save_credentials_requires_config_and_secret(tmp_path: Path) -> None:
    no_config = make_env(tmp_path / "a", with_config=False)
    assert isinstance(
        no_config.service.save_credentials(ACCESS_KEY, CANARY_SECRET), Err
    )

    env = make_env(tmp_path / "b")
    assert isinstance(env.service.save_credentials(ACCESS_KEY, ""), Err)
    assert isinstance(env.service.save_credentials("", CANARY_SECRET), Err)
    assert env.user_config.secret_stored() is False


def test_simulator_sends_three_kinds_once_through_sending_path(
    tmp_path: Path,
) -> None:
    env = make_env(tmp_path)

    first = env.service.run_simulator()
    second = env.service.run_simulator()

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    recipients = [str(message.to) for message in env.gateway.messages]
    assert recipients == [
        "success@simulator.amazonses.com",
        "bounce@simulator.amazonses.com",
        "complaint@simulator.amazonses.com",
    ]
    state = env.repository.state
    assert state.simulator_success_at == NOW
    assert state.simulator_bounce_at == NOW
    assert state.simulator_complaint_at == NOW
    view = env.service.view(SIGN_IN)
    simulator = next(
        item for item in view.assessments if item.step is WizardStep.SIMULATOR
    )
    assert simulator.state is StepState.DONE


def test_simulator_records_error_and_retries_only_missing_kinds(
    tmp_path: Path,
) -> None:
    env = make_env(tmp_path, SesWizardState(simulator_success_at=NOW))
    env.gateway.fail_next(
        SendError(ErrorClass.CONFIGURATION, "SesNotConfigured", "Not configured.")
    )
    result = env.service.run_simulator()

    assert isinstance(result, Err)
    assert result.error.code == "SesNotConfigured"
    assert [str(message.to) for message in env.gateway.messages] == [
        "bounce@simulator.amazonses.com"
    ]
    assert env.repository.state.simulator_success_at == NOW
    assert env.repository.state.simulator_bounce_at is None
    assert (
        env.repository.state.simulator_error_code == "SesNotConfigured: Not configured."
    )

    retry = env.service.run_simulator()
    assert isinstance(retry, Ok)
    assert [str(message.to) for message in env.gateway.messages] == [
        "bounce@simulator.amazonses.com",
        "bounce@simulator.amazonses.com",
        "complaint@simulator.amazonses.com",
    ]
    assert env.repository.state.simulator_error_code == ""


def test_goto_step_persists_resume_point(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    env.service.goto_step(4)
    env.service.goto_step(99)

    assert env.repository.state.current_step == WizardStep(6).value
    env.service.goto_step(0)
    assert env.repository.state.current_step == 1


def test_view_shows_live_dkim_tokens_when_identity_exists(tmp_path: Path) -> None:
    env = make_env(tmp_path, SesWizardState(sending_subdomain="send.example.com"))
    env.setup.set_identity(
        "send.example.com", Ok(identity_snapshot("send.example.com"))
    )

    view = env.service.view(SIGN_IN)

    assert view.dns_records[0].host == "token-one._domainkey.send.example.com"
    assert view.dns_records[0].is_placeholder is False


def test_view_skips_live_checks_until_credentials_saved(tmp_path: Path) -> None:
    env = make_env(
        tmp_path,
        SesWizardState(
            region="us-east-1",
            sending_subdomain="send.example.com",
            test_inbox="tester@example.org",
        ),
    )
    env.setup.is_fake = False

    view = env.service.view(SIGN_IN)

    assert env.setup.identity_requests == []
    assert env.setup.account_requests == 0
    subdomain = next(
        item for item in view.assessments if item.step is WizardStep.SUBDOMAIN
    )
    assert subdomain.detail == "awaiting_credentials"

    saved = env.service.save_credentials(ACCESS_KEY, CANARY_SECRET)
    assert isinstance(saved, Ok)
    env.service.view(SIGN_IN)
    assert env.setup.account_requests == 1


def test_production_step_locked_until_licence_active(tmp_path: Path) -> None:
    env = make_env(tmp_path, license_status=LicenseStatus.SUSPENDED)

    assert env.service.view(SIGN_IN).production_unlocked is False
    result = env.service.save_production("https://example.com", True)

    assert isinstance(result, Err)
    assert result.error[0].field == "production"
    assert env.repository.state.production_requested_at is None
