from email import policy
from email.message import EmailMessage
from email.utils import formataddr
from typing import Mapping, Protocol, TypedDict, cast, overload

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
from mailer.domain.rendering import RenderedMessage
from mailer.domain.values import EmailAddress, ProviderMessageId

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


class SesRawContent(TypedDict):
    Data: bytes


class SesContent(TypedDict):
    Raw: SesRawContent


class SesDestination(TypedDict):
    ToAddresses: list[str]


class SesSendResponse(TypedDict, total=False):
    MessageId: str


class SesDkimAttributes(TypedDict, total=False):
    Status: str
    SigningEnabled: bool


class SesIdentityResponse(TypedDict, total=False):
    VerificationStatus: str
    VerifiedForSendingStatus: bool
    DkimAttributes: SesDkimAttributes


class SesAccountResponse(TypedDict, total=False):
    ProductionAccessEnabled: bool
    SendingEnabled: bool
    EnforcementStatus: str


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
        try:
            response = self._client.get_email_identity(EmailIdentity=str(identity))
        except ClientError as error:
            return Err(client_send_error(error))
        except CREDENTIAL_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.CONFIGURATION))
        except NETWORK_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        except BotoCoreError as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        return Ok(identity_status_from_response(identity, response))

    def account_status(self) -> Result[AccountCheck, SendError]:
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
        return Ok(account_status_from_response(response))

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


def raw_mime(message: OutgoingMessage) -> bytes:
    mime = EmailMessage(policy=policy.SMTP)
    mime["From"] = formataddr((message.from_name, str(message.from_address)))
    mime["To"] = str(message.to)
    mime["Reply-To"] = str(message.reply_to)
    mime["Subject"] = message.subject
    if isinstance(message, RenderedMessage):
        for name, value in message.headers:
            mime[name] = value
    mime.set_content(message.text_body)
    if message.html_body is not None:
        mime.add_alternative(message.html_body, subtype="html")
    return mime.as_bytes()


def provider_result(
    response: SesSendResponse,
) -> Result[ProviderMessageId, SendError]:
    message_id = response.get("MessageId", "")
    if not message_id.strip():
        return Err(
            SendError(
                ErrorClass.TRANSIENT,
                "MissingProviderMessageId",
                "SES accepted the message without a provider message id.",
            )
        )
    return Ok(ProviderMessageId(message_id))


def identity_status_from_response(
    identity: EmailAddress | str, response: SesIdentityResponse
) -> IdentityCheck:
    raw_status = response.get("VerificationStatus", "NOT_STARTED")
    verified = raw_status == "SUCCESS" and response.get(
        "VerifiedForSendingStatus", False
    )
    dkim = response.get("DkimAttributes", {})
    dkim_status = dkim.get("Status", "NOT_STARTED")
    return IdentityCheck(str(identity), verified, dkim_status, raw_status)


def account_status_from_response(response: SesAccountResponse) -> AccountCheck:
    return AccountCheck(
        response.get("ProductionAccessEnabled", False),
        response.get("SendingEnabled", False),
        response.get("EnforcementStatus", ""),
    )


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
