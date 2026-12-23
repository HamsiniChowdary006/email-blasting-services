from tests.fakes.messages import address, rendered_message

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import AccountCheck, IdentityCheck, OutgoingMessage
from mailer.domain.ses_setup import SesAccountSnapshot, SesIdentitySnapshot
from mailer.domain.user_config import (
    SecretValue,
    SesAccessKeyId,
    SesCredentials,
    SesRegion,
)
from mailer.domain.values import EmailAddress, ProviderMessageId
from mailer.infra.mail.configured_gateway import ConfiguredSesGateway

CANARY_SECRET = "canarysecretphrasenotrealcredential"
EXPECTED_BUILDS = 2


class StubGateway:
    is_fake = False

    def __init__(self, label: str) -> None:
        self.label = label
        self.sent: list[OutgoingMessage] = []

    def send(self, message: OutgoingMessage) -> Result[ProviderMessageId, SendError]:
        self.sent.append(message)
        return Ok(ProviderMessageId(self.label))

    def identity_status(
        self, identity: EmailAddress
    ) -> Result[IdentityCheck, SendError]:
        return Ok(IdentityCheck(str(identity), True, "SUCCESS", "SUCCESS"))

    def account_status(self) -> Result[AccountCheck, SendError]:
        return Ok(AccountCheck(True, True, "HEALTHY"))

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]:
        return Ok(SesIdentitySnapshot(identity, True, "SUCCESS", "SUCCESS"))

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]:
        return Ok(SesAccountSnapshot(True, True, "HEALTHY"))


class StubCredentialSource:
    def __init__(self, credentials: SesCredentials | None) -> None:
        self.value = credentials

    def credentials(self) -> SesCredentials | None:
        return self.value


def explicit_credentials(secret: str = CANARY_SECRET) -> SesCredentials:
    return SesCredentials(
        SesRegion("ap-south-1"),
        SesAccessKeyId("AKIAIOSFODNN7EXAMPLE"),
        SecretValue(secret),
    )


def test_gateway_rebuilds_only_when_credentials_change() -> None:
    source = StubCredentialSource(explicit_credentials())
    built: list[SesCredentials] = []

    def factory(credentials: SesCredentials) -> StubGateway:
        built.append(credentials)
        return StubGateway(f"gateway-{len(built)}")

    gateway = ConfiguredSesGateway(source, factory)
    first = gateway.send(rendered_message())
    second = gateway.send(rendered_message())
    source.value = explicit_credentials("rotated-secret-value-0987654321")
    third = gateway.send(rendered_message())

    assert first == Ok(ProviderMessageId("gateway-1"))
    assert second == Ok(ProviderMessageId("gateway-1"))
    assert third == Ok(ProviderMessageId("gateway-2"))
    assert len(built) == EXPECTED_BUILDS
    assert CANARY_SECRET not in repr(gateway)


def test_gateway_without_config_is_a_configuration_error() -> None:
    gateway = ConfiguredSesGateway(
        StubCredentialSource(None), lambda c: StubGateway("x")
    )

    result = gateway.send(rendered_message())

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "SesNotConfigured"


def test_access_key_without_secret_is_a_configuration_error() -> None:
    credentials = SesCredentials(
        SesRegion("us-east-1"), SesAccessKeyId("AKIAIOSFODNN7EXAMPLE"), None
    )
    gateway = ConfiguredSesGateway(
        StubCredentialSource(credentials), lambda c: StubGateway("x")
    )

    result = gateway.identity_status(address("sender@send.example.com"))

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION
    assert result.error.code == "SesSecretMissing"


def test_default_credential_chain_is_used_without_access_key() -> None:
    credentials = SesCredentials(SesRegion("eu-west-1"), None, None)
    seen: list[SesCredentials] = []

    def factory(value: SesCredentials) -> StubGateway:
        seen.append(value)
        return StubGateway("default-chain")

    gateway = ConfiguredSesGateway(StubCredentialSource(credentials), factory)
    result = gateway.account_status()

    assert isinstance(result, Ok)
    assert seen == [credentials]
