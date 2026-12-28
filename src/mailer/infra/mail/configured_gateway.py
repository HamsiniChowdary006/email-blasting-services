from threading import Lock
from typing import Callable, Protocol

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import (
    AccountCheck,
    IdentityCheck,
    OutgoingMessage,
    SesCredentialSource,
)
from mailer.domain.ses_setup import SesAccountSnapshot, SesIdentitySnapshot
from mailer.domain.user_config import SesCredentials
from mailer.domain.values import EmailAddress, ProviderMessageId


class SesGateway(Protocol):
    @property
    def is_fake(self) -> bool: ...

    def send(
        self, message: OutgoingMessage
    ) -> Result[ProviderMessageId, SendError]: ...

    def identity_status(
        self, identity: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]: ...

    def account_status(self) -> Result[AccountCheck, SendError]: ...

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]: ...

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]: ...


NOT_CONFIGURED = SendError(
    ErrorClass.CONFIGURATION,
    "SesNotConfigured",
    "Sending settings are not saved yet. Open Settings and save them.",
)
SECRET_MISSING = SendError(
    ErrorClass.CONFIGURATION,
    "SesSecretMissing",
    "An SES access key is saved without its secret. Open Settings and enter it.",
)


class ConfiguredSesGateway:
    @property
    def is_fake(self) -> bool:
        return False

    def __init__(
        self,
        source: SesCredentialSource,
        factory: Callable[[SesCredentials], SesGateway],
    ) -> None:
        self._source = source
        self._factory = factory
        self._lock = Lock()
        self._cached_credentials: SesCredentials | None = None
        self._cached_gateway: SesGateway | None = None

    def send(self, message: OutgoingMessage) -> Result[ProviderMessageId, SendError]:
        gateway = self.gateway()
        if isinstance(gateway, Err):
            return gateway
        return gateway.value.send(message)

    def identity_status(
        self, identity: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]:
        gateway = self.gateway()
        if isinstance(gateway, Err):
            return gateway
        return gateway.value.identity_status(identity)

    def account_status(self) -> Result[AccountCheck, SendError]:
        gateway = self.gateway()
        if isinstance(gateway, Err):
            return gateway
        return gateway.value.account_status()

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]:
        gateway = self.gateway()
        if isinstance(gateway, Err):
            return gateway
        return gateway.value.setup_identity_status(identity)

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]:
        gateway = self.gateway()
        if isinstance(gateway, Err):
            return gateway
        return gateway.value.setup_account_status()

    def gateway(self) -> Result[SesGateway, SendError]:
        credentials = self._source.credentials()
        if credentials is None:
            return Err(NOT_CONFIGURED)
        if credentials.access_key_id is not None and credentials.secret is None:
            return Err(SECRET_MISSING)
        with self._lock:
            if self._cached_gateway is None or credentials != self._cached_credentials:
                self._cached_gateway = self._factory(credentials)
                self._cached_credentials = credentials
            return Ok(self._cached_gateway)
