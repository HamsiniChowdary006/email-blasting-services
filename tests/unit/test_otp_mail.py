import io
import json
import logging
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import pytest
from botocore.exceptions import (  # type: ignore[import-untyped]
    ClientError,
    NoCredentialsError,
)

from mailer.domain.errors import Err, ErrorClass, Ok
from mailer.infra.mail.ses_gateway_types import SesDestination, SesSendResponse
from service.bootstrap import build_from_settings
from service.config import settings_from_mapping
from service.infra.adapters import FakeOtpMailer
from service.infra.otp_mail import (
    DevOtpMailer,
    OtpMailIdentity,
    OtpSesContent,
    ResendOtpMailer,
    SesOtpMailer,
)

FROM_ADDRESS = "codes@accounts.example.com"
TO_ADDRESS = "asha@acme.example.com"
CODE = "123456"


class RecordingTransport:
    def __init__(self, status: int = 200, failure: Exception | None = None) -> None:
        self.status = status
        self.failure = failure
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> int:
        self.requests.append(request)
        if self.failure is not None:
            raise self.failure
        return self.status


def resend_mailer(transport: RecordingTransport) -> ResendOtpMailer:
    return ResendOtpMailer(
        api_key="re_test_key",
        identity=OtpMailIdentity(FROM_ADDRESS, "Claims Mailer", 10),
        transport=transport,
    )


def test_resend_sends_code_over_https_with_bearer_key() -> None:
    transport = RecordingTransport()
    result = resend_mailer(transport).deliver_otp(TO_ADDRESS, CODE)
    assert isinstance(result, Ok)
    request = transport.requests[0]
    assert request.full_url == "https://api.resend.com/emails"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer re_test_key"
    assert request.get_header("Content-type") == "application/json"
    assert request.get_header("User-agent") == "ClaimsMailer/0.1.0"
    assert request.get_header("Accept") == "application/json"
    data = request.data
    assert isinstance(data, bytes)
    body = json.loads(data.decode())
    assert body["from"] == FROM_ADDRESS
    assert body["to"] == [TO_ADDRESS]
    assert CODE not in body["subject"]
    assert CODE in body["text"]
    assert "10 minutes" in body["text"]


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, ErrorClass.CONFIGURATION),
        (403, ErrorClass.CONFIGURATION),
        (422, ErrorClass.PERMANENT),
        (429, ErrorClass.TRANSIENT),
        (500, ErrorClass.TRANSIENT),
    ],
)
def test_resend_http_failure_is_classified(status: int, kind: ErrorClass) -> None:
    failure = urllib.error.HTTPError(
        "https://api.resend.com/emails", status, "rejected", hdrs=Message(), fp=None
    )
    result = resend_mailer(RecordingTransport(failure=failure)).deliver_otp(
        TO_ADDRESS, CODE
    )
    assert isinstance(result, Err)
    assert result.error.kind is kind
    assert result.error.code == f"resend_http_{status}"
    assert CODE not in result.error.message


def test_resend_error_body_name_and_message_are_captured() -> None:
    body = json.dumps(
        {
            "statusCode": 403,
            "name": "validation_error",
            "message": "The from field is not verified.",
        }
    ).encode()
    failure = urllib.error.HTTPError(
        "https://api.resend.com/emails",
        403,
        "rejected",
        hdrs=Message(),
        fp=io.BytesIO(body),
    )
    result = resend_mailer(RecordingTransport(failure=failure)).deliver_otp(
        TO_ADDRESS, CODE
    )
    assert isinstance(result, Err)
    assert result.error.code.startswith("resend_http_403")
    assert "validation_error" in result.error.code
    assert "The from field is not verified." in result.error.code
    assert CODE not in result.error.code
    assert "fake-key" not in result.error.code


def test_resend_malformed_error_body_falls_back_to_status_code() -> None:
    failure = urllib.error.HTTPError(
        "https://api.resend.com/emails",
        403,
        "rejected",
        hdrs=Message(),
        fp=io.BytesIO(b"<html>blocked</html>"),
    )
    result = resend_mailer(RecordingTransport(failure=failure)).deliver_otp(
        TO_ADDRESS, CODE
    )
    assert isinstance(result, Err)
    assert result.error.code == "resend_http_403"


def test_resend_network_failure_is_transient() -> None:
    failure = urllib.error.URLError("connection refused")
    result = resend_mailer(RecordingTransport(failure=failure)).deliver_otp(
        TO_ADDRESS, CODE
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.TRANSIENT
    assert result.error.code == "resend_unreachable"


class RecordingSesClient:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls: list[tuple[str, SesDestination, OtpSesContent]] = []

    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: OtpSesContent,
    ) -> SesSendResponse:
        self.calls.append((FromEmailAddress, Destination, Content))
        if self.failure is not None:
            raise self.failure
        return {"MessageId": "message-1"}


def ses_mailer(client: RecordingSesClient) -> SesOtpMailer:
    return SesOtpMailer(
        client_factory=lambda: client,
        identity=OtpMailIdentity(FROM_ADDRESS, "Claims Mailer", 10),
    )


def test_ses_sends_simple_email_with_code() -> None:
    client = RecordingSesClient()
    result = ses_mailer(client).deliver_otp(TO_ADDRESS, CODE)
    assert isinstance(result, Ok)
    from_address, destination, content = client.calls[0]
    assert from_address == FROM_ADDRESS
    assert destination == {"ToAddresses": [TO_ADDRESS]}
    simple = content["Simple"]
    assert CODE not in simple["Subject"]["Data"]
    assert CODE in simple["Body"]["Text"]["Data"]
    assert "10 minutes" in simple["Body"]["Text"]["Data"]


def test_ses_unverified_identity_is_configuration_error() -> None:
    failure = ClientError(
        {
            "Error": {
                "Code": "MessageRejected",
                "Message": "Email address is not verified.",
            }
        },
        "SendEmail",
    )
    result = ses_mailer(RecordingSesClient(failure)).deliver_otp(TO_ADDRESS, CODE)
    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION


def test_ses_throttling_is_transient_error() -> None:
    failure = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "slow down"}},
        "SendEmail",
    )
    result = ses_mailer(RecordingSesClient(failure)).deliver_otp(TO_ADDRESS, CODE)
    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.TRANSIENT


def test_ses_missing_credentials_is_configuration_error() -> None:
    result = ses_mailer(RecordingSesClient(NoCredentialsError())).deliver_otp(
        TO_ADDRESS, CODE
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.CONFIGURATION


def test_only_dev_mailer_exposes_the_code() -> None:
    assert DevOtpMailer(expiry_minutes=10).dev_code(CODE) == CODE
    assert FakeOtpMailer().dev_code(CODE) is None
    assert resend_mailer(RecordingTransport()).dev_code(CODE) is None
    assert ses_mailer(RecordingSesClient()).dev_code(CODE) is None


def test_dev_mailer_logs_code_with_masked_email(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="service.infra.otp_mail"):
        result = DevOtpMailer(expiry_minutes=10).deliver_otp(TO_ADDRESS, CODE)
    assert isinstance(result, Ok)
    assert CODE in caplog.text
    assert TO_ADDRESS not in caplog.text
    assert "a***@acme.example.com" in caplog.text


def base_values(tmp_path: Path) -> dict[str, str]:
    return {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_DATABASE_PATH": str(tmp_path / "service.db"),
    }


@pytest.mark.parametrize(
    ("extra", "mailer_type"),
    [
        ({"SERVICE_OTP_PROVIDER": "fake"}, FakeOtpMailer),
        ({"SERVICE_OTP_PROVIDER": "dev"}, DevOtpMailer),
        (
            {
                "SERVICE_OTP_PROVIDER": "resend",
                "SERVICE_OTP_API_KEY": "re_test_key",
                "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
            },
            ResendOtpMailer,
        ),
        (
            {
                "SERVICE_OTP_PROVIDER": "ses",
                "SERVICE_OTP_FROM_ADDRESS": FROM_ADDRESS,
                "SERVICE_OTP_REGION": "ap-south-1",
            },
            SesOtpMailer,
        ),
    ],
)
def test_bootstrap_selects_configured_otp_provider(
    tmp_path: Path, extra: dict[str, str], mailer_type: type[object]
) -> None:
    settings = settings_from_mapping({**base_values(tmp_path), **extra})
    built = build_from_settings(settings)
    assert isinstance(built.deps.mailer, mailer_type)
