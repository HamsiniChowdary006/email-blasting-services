import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol, TypedDict, cast

import boto3  # type: ignore[import-untyped]
from botocore.exceptions import (  # type: ignore[import-untyped]
    BotoCoreError,
    ClientError,
)

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.values import EmailAddress, masked_email
from mailer.infra.mail.ses_gateway import (
    CREDENTIAL_ERRORS,
    NETWORK_ERRORS,
    client_send_error,
    exception_send_error,
)
from mailer.infra.mail.ses_gateway_types import SesDestination, SesSendResponse
from mailer.infra.system.http_client import http_request
from service.infra.adapters import SentOtp

logger = logging.getLogger(__name__)

RESEND_ENDPOINT = "https://api.resend.com/emails"
HTTP_TIMEOUT_SECONDS = 10
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500
ERROR_BODY_MAX_BYTES = 4096


@dataclass(frozen=True)
class OtpMailIdentity:
    from_address: str
    product_name: str
    expiry_minutes: int


def otp_subject(product_name: str, code: str) -> str:
    return f"{product_name} verification code: {code}"


def otp_body(product_name: str, code: str, expiry_minutes: int) -> str:
    return (
        f"Your {product_name} verification code is {code}.\n\n"
        f"It expires in {expiry_minutes} minutes. "
        "If you did not request this code, ignore this email.\n"
    )


class DevOtpMailer:
    def __init__(self, expiry_minutes: int) -> None:
        self.expiry_minutes = expiry_minutes
        self.sent: list[SentOtp] = []

    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]:
        self.sent.append(SentOtp(email, code))
        logger.warning(
            "DEV OTP for %s: %s (expires in %d minutes; dev provider, no email sent)",
            masked_email(EmailAddress(email)),
            code,
            self.expiry_minutes,
        )
        return Ok(None)

    def dev_code(self, code: str) -> str | None:
        return code


ResendTransport = Callable[[urllib.request.Request], int]


def https_transport(request: urllib.request.Request) -> int:
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        response.read()
        return int(response.status)


class ResendOtpMailer:
    def __init__(
        self,
        api_key: str,
        identity: OtpMailIdentity,
        transport: ResendTransport = https_transport,
    ) -> None:
        self._api_key = api_key
        self._identity = identity
        self._transport = transport

    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]:
        try:
            self._transport(self._request(email, code))
        except urllib.error.HTTPError as error:
            return Err(resend_http_error(error.code, read_error_body(error)))
        except (urllib.error.URLError, OSError, ValueError):
            return Err(
                SendError(
                    ErrorClass.TRANSIENT,
                    "resend_unreachable",
                    "Resend could not be reached.",
                )
            )
        return Ok(None)

    def dev_code(self, code: str) -> str | None:
        return None

    def _request(self, email: str, code: str) -> urllib.request.Request:
        payload = {
            "from": self._identity.from_address,
            "to": [email],
            "subject": otp_subject(self._identity.product_name, code),
            "text": otp_body(
                self._identity.product_name, code, self._identity.expiry_minutes
            ),
        }
        return http_request(
            RESEND_ENDPOINT,
            data=json.dumps(payload).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
        )


ERROR_DETAIL_MAX_CHARS = 200


def read_error_body(error: urllib.error.HTTPError) -> bytes:
    try:
        return bytes(error.read(ERROR_BODY_MAX_BYTES))
    except (OSError, ValueError):
        return b""


def resend_error_detail(body: bytes) -> str:
    try:
        parsed: object = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    parts = [
        value.strip()
        for key in ("name", "message")
        if isinstance((value := parsed.get(key)), str) and value.strip()
    ]
    return ": ".join(parts)[:ERROR_DETAIL_MAX_CHARS]


def resend_http_error(status: int, body: bytes = b"") -> SendError:
    if status in (HTTP_UNAUTHORIZED, HTTP_FORBIDDEN):
        kind = ErrorClass.CONFIGURATION
    elif status == HTTP_TOO_MANY_REQUESTS or status >= HTTP_SERVER_ERROR:
        kind = ErrorClass.TRANSIENT
    else:
        kind = ErrorClass.PERMANENT
    detail = resend_error_detail(body)
    code = f"resend_http_{status}" + (f":{detail}" if detail else "")
    return SendError(kind, code, "Resend rejected the request.")


class OtpSesText(TypedDict):
    Data: str


class OtpSesBody(TypedDict):
    Text: OtpSesText


class OtpSesSimple(TypedDict):
    Subject: OtpSesText
    Body: OtpSesBody


class OtpSesContent(TypedDict):
    Simple: OtpSesSimple


class OtpSesClient(Protocol):
    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: OtpSesContent,
    ) -> SesSendResponse: ...


class SesOtpMailer:
    def __init__(
        self,
        client_factory: Callable[[], OtpSesClient],
        identity: OtpMailIdentity,
    ) -> None:
        self._client_factory = client_factory
        self._client: OtpSesClient | None = None
        self._identity = identity

    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]:
        try:
            self._ses_client().send_email(
                FromEmailAddress=self._identity.from_address,
                Destination={"ToAddresses": [email]},
                Content=self._content(code),
            )
        except ClientError as error:
            return Err(client_send_error(error))
        except CREDENTIAL_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.CONFIGURATION))
        except NETWORK_ERRORS as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        except BotoCoreError as error:
            return Err(exception_send_error(error, ErrorClass.TRANSIENT))
        return Ok(None)

    def dev_code(self, code: str) -> str | None:
        return None

    def _ses_client(self) -> OtpSesClient:
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def _content(self, code: str) -> OtpSesContent:
        return {
            "Simple": {
                "Subject": {"Data": otp_subject(self._identity.product_name, code)},
                "Body": {
                    "Text": {
                        "Data": otp_body(
                            self._identity.product_name,
                            code,
                            self._identity.expiry_minutes,
                        )
                    }
                },
            }
        }


def build_ses_otp_mailer(region: str, identity: OtpMailIdentity) -> SesOtpMailer:
    def client_factory() -> OtpSesClient:
        return cast(OtpSesClient, boto3.client("sesv2", region_name=region))

    return SesOtpMailer(client_factory, identity)
