from email import message_from_bytes, policy
from email.message import EmailMessage, Message
from email.policy import Policy
from typing import cast

import pytest
from botocore.exceptions import (  # type: ignore[import-untyped]
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
    ParamValidationError,
    PartialCredentialsError,
    ReadTimeoutError,
)
from tests.fakes.messages import (
    REPLY_TO_ADDRESS,
    SENDER_ADDRESS,
    UNSUBSCRIBE_URL,
    address,
    rendered_message,
    transactional_message,
)
from tests.fakes.ses import StubSesClient, client_error

from mailer.domain.errors import Err, ErrorClass, Ok
from mailer.domain.values import ProviderMessageId
from mailer.infra.mail.ses_gateway import SesMailGateway


def parsed(raw: bytes) -> EmailMessage:
    default_policy = cast("Policy[Message[str, str]]", policy.default)
    message = message_from_bytes(raw, _class=EmailMessage, policy=default_policy)
    assert isinstance(message, EmailMessage)
    return message


def part_text(message: EmailMessage, subtype: str) -> str:
    part = message.get_body((subtype,))
    assert part is not None
    content = part.get_content()
    assert isinstance(content, str)
    return content


def test_ses_gateway_returns_provider_message_id() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.send(rendered_message())

    assert result == Ok(ProviderMessageId("ses-message-1"))


def test_ses_gateway_sends_raw_mime_with_unsubscribe_headers() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    gateway.send(rendered_message())

    recorded = client.sent[0]
    assert recorded.from_address == SENDER_ADDRESS
    assert recorded.destination == {"ToAddresses": ["jane@example.com"]}
    assert recorded.configuration_set is None
    assert b"List-Unsubscribe-Post: List-Unsubscribe=One-Click" in recorded.raw
    message = parsed(recorded.raw)
    assert message["From"] == SENDER_ADDRESS
    assert message["To"] == "jane@example.com"
    assert message["Reply-To"] == REPLY_TO_ADDRESS
    assert message["Subject"] == "Hello Jane"
    assert message["List-Unsubscribe"] == f"<{UNSUBSCRIBE_URL}>"
    assert message["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert UNSUBSCRIBE_URL in part_text(message, "plain")
    assert "your claim update is ready" in part_text(message, "plain")
    assert UNSUBSCRIBE_URL in part_text(message, "html")
    assert "Unsubscribe" in part_text(message, "html")


def test_ses_gateway_passes_configuration_set_when_configured() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client, configuration_set="claims-mailer")

    gateway.send(rendered_message())

    assert client.sent[0].configuration_set == "claims-mailer"


def test_ses_gateway_transactional_text_only_has_no_unsubscribe_headers() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.send(transactional_message())

    assert isinstance(result, Ok)
    message = parsed(client.sent[0].raw)
    assert message["List-Unsubscribe"] is None
    assert message["List-Unsubscribe-Post"] is None
    assert message["Subject"] == "Your sign-in code"
    assert message.get_content_type() == "text/plain"
    assert "123456" in part_text(message, "plain")


def test_ses_gateway_transactional_with_html_sends_alternative() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)

    gateway.send(transactional_message(html_body="<p>Your sign-in code is 123456.</p>"))

    message = parsed(client.sent[0].raw)
    assert message.get_content_type() == "multipart/alternative"
    assert "123456" in part_text(message, "plain")
    assert "123456" in part_text(message, "html")


def test_ses_gateway_preserves_non_ascii_subject_and_body() -> None:
    client = StubSesClient()
    gateway = SesMailGateway(client)
    from mailer.domain.transactional import (
        TransactionalRequest,
        build_transactional_message,
    )

    built = build_transactional_message(
        TransactionalRequest(
            address("jane@example.com"),
            address(SENDER_ADDRESS),
            address(REPLY_TO_ADDRESS),
            "Votre code — 123456",
            "Votre code est 123456. Merci !",
        )
    )
    assert isinstance(built, Ok)

    gateway.send(built.value)

    message = parsed(client.sent[0].raw)
    assert message["Subject"] == "Votre code — 123456"
    assert "Merci" in part_text(message, "plain")


@pytest.mark.parametrize(
    ("code", "status", "message", "expected"),
    [
        ("Throttling", 429, "Rate exceeded", ErrorClass.TRANSIENT),
        ("TooManyRequestsException", 429, "Slow down", ErrorClass.TRANSIENT),
        ("InternalServiceErrorException", 500, "Internal error", ErrorClass.TRANSIENT),
        ("ServiceUnavailable", 503, "Unavailable", ErrorClass.TRANSIENT),
        ("LimitExceededException", 400, "Quota exceeded", ErrorClass.TRANSIENT),
        ("SomeUnknownCode", 400, "Mystery failure", ErrorClass.TRANSIENT),
        ("MessageRejected", 400, "Invalid address", ErrorClass.PERMANENT),
        ("BadRequestException", 400, "Malformed request", ErrorClass.PERMANENT),
        ("InvalidParameterValue", 400, "Bad parameter", ErrorClass.PERMANENT),
        (
            "MessageRejected",
            400,
            "Email address is not verified. The following identities failed",
            ErrorClass.CONFIGURATION,
        ),
        (
            "MailFromDomainNotVerifiedException",
            400,
            "Domain not verified",
            ErrorClass.CONFIGURATION,
        ),
        ("SendingPausedException", 400, "Sending paused", ErrorClass.CONFIGURATION),
        (
            "AccountSuspendedException",
            403,
            "Account suspended",
            ErrorClass.CONFIGURATION,
        ),
        ("AccessDeniedException", 403, "Access denied", ErrorClass.CONFIGURATION),
        (
            "InvalidClientTokenId",
            403,
            "Token invalid",
            ErrorClass.CONFIGURATION,
        ),
        (
            "ConfigurationSetDoesNotExistException",
            400,
            "No such set",
            ErrorClass.CONFIGURATION,
        ),
        ("NotFoundException", 404, "Not found", ErrorClass.CONFIGURATION),
    ],
)
def test_ses_gateway_classifies_client_errors(
    code: str, status: int, message: str, expected: ErrorClass
) -> None:
    client = StubSesClient()
    client.error = client_error(code, status, message)
    gateway = SesMailGateway(client)

    result = gateway.send(rendered_message())

    assert isinstance(result, Err)
    assert result.error.kind is expected
    assert result.error.code == code
    assert result.error.message == message


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (NoCredentialsError(), ErrorClass.CONFIGURATION),
        (
            PartialCredentialsError(provider="env", cred_var="AWS_ACCESS_KEY_ID"),
            ErrorClass.CONFIGURATION,
        ),
        (ParamValidationError(report="bad request"), ErrorClass.CONFIGURATION),
        (
            EndpointConnectionError(
                endpoint_url="https://email.us-east-1.amazonaws.com"
            ),
            ErrorClass.TRANSIENT,
        ),
        (
            ConnectTimeoutError(endpoint_url="https://email.us-east-1.amazonaws.com"),
            ErrorClass.TRANSIENT,
        ),
        (
            ReadTimeoutError(endpoint_url="https://email.us-east-1.amazonaws.com"),
            ErrorClass.TRANSIENT,
        ),
    ],
)
def test_ses_gateway_classifies_botocore_exceptions(
    error: Exception, expected: ErrorClass
) -> None:
    client = StubSesClient()
    client.error = error
    gateway = SesMailGateway(client)

    result = gateway.send(rendered_message())

    assert isinstance(result, Err)
    assert result.error.kind is expected
    assert result.error.code == type(error).__name__


def test_ses_gateway_unbuildable_message_is_permanent() -> None:
    from tests.fakes.messages import sender_identity

    from mailer.domain.records import ListType, NewRecipient
    from mailer.domain.rendering import RenderRequest, render_message
    from mailer.domain.values import EmailAddress

    built = render_message(
        RenderRequest(
            "Subject",
            "Body",
            NewRecipient(EmailAddress("bad\n@example.com"), ListType.COLD),
            sender_identity(),
            UNSUBSCRIBE_URL,
        )
    )
    assert isinstance(built, Ok)
    client = StubSesClient()
    gateway = SesMailGateway(client)

    result = gateway.send(built.value)

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.PERMANENT
    assert result.error.code == "InvalidMessageContent"
    assert client.sent == []


def test_ses_gateway_missing_message_id_is_transient() -> None:
    client = StubSesClient()
    client.send_result = {}
    gateway = SesMailGateway(client)

    result = gateway.send(rendered_message())

    assert isinstance(result, Err)
    assert result.error.kind is ErrorClass.TRANSIENT
    assert result.error.code == "MissingProviderMessageId"
