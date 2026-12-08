from types import SimpleNamespace

import pytest
from botocore.exceptions import NoCredentialsError  # type: ignore[import-untyped]
from tests.fakes.messages import SENDER_ADDRESS, address, rendered_message
from tests.fakes.ses import StubSesClient, client_error

from mailer.domain.errors import Err, ErrorClass, Ok
from mailer.infra.mail import ses_gateway as ses_gateway_module
from mailer.infra.mail.ses_gateway import SesMailGateway, build_ses_gateway


def test_ses_gateway_identity_status_verified() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.identity_status(address(SENDER_ADDRESS))

    assert client.identity_requests == [SENDER_ADDRESS]
    assert isinstance(result, Ok)
    assert result.value.identity == SENDER_ADDRESS
    assert result.value.verified_for_sending is True
    assert result.value.raw_status == "SUCCESS"
    assert result.value.dkim_status == "SUCCESS"
    assert result.value.is_fake is False


@pytest.mark.parametrize(
    "raw_status",
    ["PENDING", "FAILED", "TEMPORARY_FAILURE", "NOT_STARTED", "SOME_FUTURE_STATUS"],
)
def test_ses_gateway_identity_status_keeps_provider_status(
    raw_status: str,
) -> None:
    client = StubSesClient()
    client.identity_result = {
        "VerificationStatus": raw_status,
        "VerifiedForSendingStatus": False,
    }
    gateway = SesMailGateway(client)

    result = gateway.identity_status(address(SENDER_ADDRESS))

    assert isinstance(result, Ok)
    assert result.value.verified_for_sending is False
    assert result.value.raw_status == raw_status
    assert result.value.dkim_status == "NOT_STARTED"


def test_ses_gateway_identity_status_success_without_sending_is_unverified() -> None:
    client = StubSesClient()
    client.identity_result = {
        "VerificationStatus": "SUCCESS",
        "VerifiedForSendingStatus": False,
        "DkimAttributes": {"Status": "PENDING"},
    }
    gateway = SesMailGateway(client)

    result = gateway.identity_status(address(SENDER_ADDRESS))

    assert isinstance(result, Ok)
    assert result.value.verified_for_sending is False
    assert result.value.dkim_status == "PENDING"


def test_ses_gateway_identity_status_accepts_domain_identity() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.identity_status("send.example.com")

    assert client.identity_requests == ["send.example.com"]
    assert isinstance(result, Ok)
    assert result.value.identity == "send.example.com"
    assert result.value.verified_for_sending is True


def test_ses_gateway_identity_status_unknown_identity_is_configuration() -> None:
    client = StubSesClient()
    client.error = client_error("NotFoundException", 404, "Identity not found")
    gateway = SesMailGateway(client)

    result = gateway.identity_status(address(SENDER_ADDRESS))

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "NotFoundException"


def test_ses_gateway_identity_status_missing_credentials_is_configuration() -> None:
    client = StubSesClient()
    client.error = NoCredentialsError()
    gateway = SesMailGateway(client)

    result = gateway.identity_status(address(SENDER_ADDRESS))

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "NoCredentialsError"


def test_ses_gateway_account_status_production() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert client.account_requests == 1
    assert isinstance(result, Ok)
    assert result.value.production_access is True
    assert result.value.sending_enabled is True
    assert result.value.enforcement_status == "HEALTHY"
    assert result.value.is_fake is False


def test_ses_gateway_account_status_sandbox() -> None:
    client = StubSesClient()
    client.account_result = {
        "ProductionAccessEnabled": False,
        "SendingEnabled": True,
        "EnforcementStatus": "HEALTHY",
    }
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert isinstance(result, Ok)
    assert result.value.production_access is False
    assert result.value.sending_enabled is True


def test_ses_gateway_account_status_sending_disabled() -> None:
    client = StubSesClient()
    client.account_result = {
        "ProductionAccessEnabled": True,
        "SendingEnabled": False,
        "EnforcementStatus": "SHUTDOWN",
    }
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert isinstance(result, Ok)
    assert result.value.production_access is True
    assert result.value.sending_enabled is False
    assert result.value.enforcement_status == "SHUTDOWN"


def test_ses_gateway_account_status_missing_fields_default_closed() -> None:
    client = StubSesClient()
    client.account_result = {}
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert isinstance(result, Ok)
    assert result.value.production_access is False
    assert result.value.sending_enabled is False
    assert result.value.enforcement_status == ""


def test_ses_gateway_account_status_access_denied_is_configuration() -> None:
    client = StubSesClient()
    client.error = client_error("AccessDeniedException", 403, "Denied")
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "AccessDeniedException"


def test_ses_gateway_account_status_throttling_is_transient() -> None:
    client = StubSesClient()
    client.error = client_error("TooManyRequestsException", 429, "Slow down")
    gateway = SesMailGateway(client)

    result = gateway.account_status()

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.TRANSIENT


def test_build_ses_gateway_creates_sesv2_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = StubSesClient()
    created: list[tuple[str, str]] = []

    def fake_client(service: str, region_name: str) -> StubSesClient:
        created.append((service, region_name))
        return client

    monkeypatch.setattr(
        ses_gateway_module, "boto3", SimpleNamespace(client=fake_client)
    )

    gateway = build_ses_gateway("us-east-1", configuration_set="claims-mailer")
    result = gateway.send(rendered_message())

    assert created == [("sesv2", "us-east-1")]
    assert isinstance(result, Ok)
    assert client.sent[0].configuration_set == "claims-mailer"
