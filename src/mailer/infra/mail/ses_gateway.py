from typing import Mapping, Protocol, cast, overload

import boto3  # type: ignore[import-untyped]
from botocore.exceptions import (  # type: ignore[import-untyped]
    BotoCoreError,
    ClientError,
    ConfigParseError,
    ConnectionClosedError,
    ConnectTimeoutError,
    CredentialRetrievalError,
    EndpointConnectionError,
    IncompleteReadError,
    InvalidConfigError,
    NoCredentialsError,
    NoRegionError,
    ParamValidationError,
    PartialCredentialsError,
    ProfileNotFound,
    ProxyConnectionError,
    ReadTimeoutError,
    UnknownCredentialError,
)

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import AccountCheck, IdentityCheck, OutgoingMessage
from mailer.domain.ses_setup import SesAccountSnapshot, SesIdentitySnapshot
from mailer.domain.values import EmailAddress, ProviderMessageId
from mailer.infra.mail.ses_gateway_types import (
    SesAccountResponse,
    SesContent,
    SesDestination,
    SesIdentityResponse,
    SesSendResponse,
)
from mailer.infra.mail.ses_responses import (
    account_snapshot_from_response,
    identity_snapshot_from_response,
    provider_result,
    raw_mime,
)

TRANSIENT_CODES = frozenset(
    {
        "BandwidthLimitExceeded",
        "InternalError",
        "InternalFailure",
        "InternalServiceErrorException",
        "LimitExceededException",
        "PriorRequestNotComplete",
        "RequestThrottled",
        "RequestTimeout",
        "RequestTimeoutException",
        "ServiceUnavailable",
        "Throttling",
        "ThrottlingException",
        "TooManyRequestsException",
    }
)
PERMANENT_CODES = frozenset(
    {
        "BadRequestException",
        "InvalidDestination",
        "InvalidMessageContent",
        "InvalidParameter",
        "InvalidParameterCombination",
        "InvalidParameterValue",
        "MessageRejected",
        "ValidationError",
    }
)
CONFIGURATION_CODES = frozenset(
    {
        "AccessDenied",
        "AccessDeniedException",
        "AccountSendingPausedException",
        "AccountSuspendedException",
        "AuthFailure",
        "ConfigurationSetDoesNotExist",
        "ConfigurationSetDoesNotExistException",
        "ConfigurationSetSendingPausedException",
        "DomainNotVerifiedException",
        "ExpiredToken",
        "ExpiredTokenException",
        "FromEmailAddressNotVerifiedException",
        "IdentityNotVerifiedException",
        "InvalidAccessKeyId",
        "InvalidClientTokenId",
        "MailFromDomainNotVerifiedException",
        "NoSuchEntity",
        "NotFoundException",
        "SendingPausedException",
        "SignatureDoesNotMatch",
        "TokenRefreshRequired",
        "UnauthorizedOperation",
    }
)
UNVERIFIED_IDENTITY_MARKERS = ("not verified", "sandbox", "unverified")
CREDENTIAL_ERRORS = (
    ConfigParseError,
    CredentialRetrievalError,
    InvalidConfigError,
    NoCredentialsError,
    NoRegionError,
    ParamValidationError,
    PartialCredentialsError,
    ProfileNotFound,
    UnknownCredentialError,
)
NETWORK_ERRORS = (
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    IncompleteReadError,
    ProxyConnectionError,
    ReadTimeoutError,
)


class SesClient(Protocol):
    @overload
    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: SesContent,
    ) -> SesSendResponse: ...

    @overload
    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: SesContent,
        ConfigurationSetName: str,
    ) -> SesSendResponse: ...

    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: SesContent,
        ConfigurationSetName: str | None = None,
    ) -> SesSendResponse: ...

    def get_email_identity(self, *, EmailIdentity: str) -> SesIdentityResponse: ...

    def get_account(self) -> SesAccountResponse: ...


class SesMailGateway:
    @property
    def is_fake(self) -> bool:
        return False

    def __init__(self, client: SesClient, configuration_set: str | None = None) -> None:
        self._client = client
        self._configuration_set = configuration_set

    def send(self, message: OutgoingMessage) -> Result[ProviderMessageId, SendError]:
        try:
            response = self._send_raw(message)
        except ValueError as error:
            return Err(
                SendError(ErrorClass.PERMANENT, "InvalidMessageContent", str(error))
            )
        except ClientError as error:
            return Err(client_send_error(error))
        except CREDENTIAL_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.CONFIGURATION))
        except NETWORK_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        except BotoCoreError as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        return provider_result(response)

    def identity_status(
        self, identity: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]:
        result = self.setup_identity_status(str(identity))
        if isinstance(result, Err):
            return result
        snapshot = result.value
        return Ok(
            IdentityCheck(
                snapshot.identity,
                snapshot.verified_for_sending,
                snapshot.dkim_status,
                snapshot.verification_status,
            )
        )

    def account_status(self) -> Result[AccountCheck, SendError]:
        result = self.setup_account_status()
        if isinstance(result, Err):
            return result
        snapshot = result.value
        return Ok(
            AccountCheck(
                snapshot.production_access,
                snapshot.sending_enabled,
                snapshot.enforcement_status,
            )
        )

    def setup_identity_status(
        self, identity: str
    ) -> Result[SesIdentitySnapshot, SendError]:
        try:
            response = self._client.get_email_identity(EmailIdentity=identity)
        except ClientError as error:
            return Err(client_send_error(error))
        except CREDENTIAL_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.CONFIGURATION))
        except NETWORK_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        except BotoCoreError as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        return Ok(identity_snapshot_from_response(identity, response))

    def setup_account_status(self) -> Result[SesAccountSnapshot, SendError]:
        try:
            response = self._client.get_account()
        except ClientError as error:
            return Err(client_send_error(error))
        except CREDENTIAL_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.CONFIGURATION))
        except NETWORK_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        except BotoCoreError as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        return Ok(account_snapshot_from_response(response))

    def _send_raw(self, message: OutgoingMessage) -> SesSendResponse:
        content: SesContent = {"Raw": {"Data": raw_mime(message)}}
        destination: SesDestination = {"ToAddresses": [str(message.to)]}
        if self._configuration_set is None:
            return self._client.send_email(
                FromEmailAddress=str(message.from_address),
                Destination=destination,
                Content=content,
            )
        return self._client.send_email(
            FromEmailAddress=str(message.from_address),
            Destination=destination,
            Content=content,
            ConfigurationSetName=self._configuration_set,
        )


def build_ses_gateway(
    region: str,
    configuration_set: str | None = None,
    access_key_id: str | None = None,
    secret_access_key: str | None = None,
) -> SesMailGateway:
    if access_key_id is not None and secret_access_key is not None:
        client = cast(
            SesClient,
            boto3.client(
                "sesv2",
                region_name=region,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
            ),
        )
    else:
        client = cast(SesClient, boto3.client("sesv2", region_name=region))
    return SesMailGateway(client, configuration_set)


def client_send_error(error: object) -> SendError:
    response = mapping_value(getattr(error, "response", None))
    error_detail = mapping_value(response.get("Error"))
    code = text_value(error_detail.get("Code"), "UnknownClientError")
    message = text_value(error_detail.get("Message"), "SES rejected the request.")
    return SendError(classify_client_error(code, message), code, message)


def classify_client_error(code: str, message: str) -> ErrorClass:
    if code == "MessageRejected" and unverified_identity_message(message):
        return ErrorClass.CONFIGURATION
    if code in CONFIGURATION_CODES:
        return ErrorClass.CONFIGURATION
    if code in PERMANENT_CODES:
        return ErrorClass.PERMANENT
    if code in TRANSIENT_CODES:
        return ErrorClass.TRANSIENT
    return ErrorClass.TRANSIENT


def unverified_identity_message(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in UNVERIFIED_IDENTITY_MARKERS)


def exception_send_error(error: object, kind: ErrorClass) -> SendError:
    code = type(error).__name__
    return SendError(kind, code, str(error) or code)


def mapping_value(value: object) -> Mapping[str, object]:
    if isinstance(value, dict):
        return cast(Mapping[str, object], value)
    return {}


def text_value(value: object, fallback: str) -> str:
    if isinstance(value, str) and value:
        return value
    return fallback
