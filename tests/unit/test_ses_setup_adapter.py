from tests.fakes.ses import StubSesClient, client_error
from tests.fakes.user_config import sample_user_config

from mailer.domain.errors import Err, ErrorClass, Ok
from mailer.domain.user_config import (
    SecretValue,
    SesAccessKeyId,
    SesCredentials,
    SesRegion,
)
from mailer.infra.mail.configured_gateway import ConfiguredSesGateway
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import SesMailGateway

SANDBOX_QUOTA = 200.0
SENT_LAST_DAY = 37.0


def test_ses_gateway_setup_identity_includes_dkim_tokens_and_zone() -> None:
    client = StubSesClient()
    client.identity_result = {
        "VerificationStatus": "PENDING",
        "VerifiedForSendingStatus": False,
        "DkimAttributes": {
            "Status": "PENDING",
            "SigningEnabled": True,
            "Tokens": ["aaa", "bbb", "ccc"],
            "SigningHostedZone": "dkim.amazonses.com",
        },
    }
    gateway = SesMailGateway(client)

    result = gateway.setup_identity_status("send.example.com")

    assert client.identity_requests == ["send.example.com"]
    assert isinstance(result, Ok)
    assert result.value.verified_for_sending is False
    assert result.value.verification_status == "PENDING"
    assert result.value.dkim_status == "PENDING"
    assert result.value.dkim_tokens == ("aaa", "bbb", "ccc")
    assert result.value.dkim_hosted_zone == "dkim.amazonses.com"
    assert result.value.is_fake is False


def test_ses_gateway_setup_account_includes_quota_and_sandbox() -> None:
    client = StubSesClient()
    client.account_result = {
        "ProductionAccessEnabled": False,
        "SendingEnabled": True,
        "EnforcementStatus": "HEALTHY",
        "SendQuota": {
            "Max24HourSend": 200.0,
            "MaxSendRate": 1.0,
            "SentLast24Hours": 37.0,
        },
    }
    gateway = SesMailGateway(client)

    result = gateway.setup_account_status()

    assert isinstance(result, Ok)
    assert result.value.production_access is False
    assert result.value.max_24_hour_send == SANDBOX_QUOTA
    assert result.value.max_send_rate == 1.0
    assert result.value.sent_last_24_hours == SENT_LAST_DAY


def test_ses_gateway_setup_missing_quota_fields_default_to_none() -> None:
    client = StubSesClient()
    client.account_result = {"ProductionAccessEnabled": True}
    gateway = SesMailGateway(client)

    result = gateway.setup_account_status()

    assert isinstance(result, Ok)
    assert result.value.max_24_hour_send is None
    assert result.value.sending_enabled is False


def test_ses_gateway_setup_errors_are_classified() -> None:
    client = StubSesClient()
    client.error = client_error("NotFoundException", 404, "Identity not found")
    gateway = SesMailGateway(client)

    result = gateway.setup_identity_status("send.example.com")

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "NotFoundException"


def test_fake_gateway_setup_snapshots_are_flagged_fake() -> None:
    gateway = FakeMailGateway()

    identity = gateway.setup_identity_status("send.example.com")
    account = gateway.setup_account_status()

    assert isinstance(identity, Ok) and identity.value.is_fake is True
    assert identity.value.dkim_tokens
    assert isinstance(account, Ok) and account.value.is_fake is True
    assert account.value.production_access is True
    assert account.value.max_24_hour_send is not None


def test_configured_gateway_delegates_setup_checks() -> None:
    config = sample_user_config()
    credentials = SesCredentials(
        SesRegion("us-east-1"),
        SesAccessKeyId("AKIAEXAMPLE1234567"),
        SecretValue("canary-secret-value-0123456789"),
    )

    class Source:
        def credentials(self) -> SesCredentials:
            return credentials

    gateway = ConfiguredSesGateway(Source(), lambda _: FakeMailGateway())
    assert config.ses_region.value == "us-east-1"

    identity = gateway.setup_identity_status("send.example.com")
    account = gateway.setup_account_status()

    assert isinstance(identity, Ok)
    assert isinstance(account, Ok)


def test_configured_gateway_setup_without_config_is_configuration_error() -> None:
    class Source:
        def credentials(self) -> None:
            return None

    gateway = ConfiguredSesGateway(Source(), lambda _: FakeMailGateway())

    result = gateway.setup_account_status()

    assert isinstance(result, Err)
    assert result.error.code == "SesNotConfigured"
