import pytest

from mailer.domain.errors import Err, Ok, ProgrammerError
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.rendering import (
    RenderErrorKind,
    RenderFailure,
    RenderRequest,
    SenderIdentity,
    render_message,
    validate_template,
)
from mailer.domain.values import EmailAddress

UNSUBSCRIBE_URL = "https://mailer.example.com/unsubscribe/token123"
POSTAL_ADDRESS = "1 Main Street, Springfield, IL 62701"
COMPANY_NAME = "Claims Co"


def sender_identity() -> SenderIdentity:
    return SenderIdentity(
        EmailAddress("sender@send.example.com"),
        EmailAddress("reply@example.com"),
        COMPANY_NAME,
        POSTAL_ADDRESS,
    )


def render_request(
    subject: str = "Hello {{first_name}}",
    body: str = "Hi {{first_name}} {{last_name}} at {{company}}.",
    recipient: NewRecipient | None = None,
    unsubscribe_url: str = UNSUBSCRIBE_URL,
) -> RenderRequest:
    return RenderRequest(
        subject,
        body,
        recipient
        or NewRecipient(
            EmailAddress("jane@example.com"), ListType.COLD, "Jane", "Doe", "Acme"
        ),
        sender_identity(),
        unsubscribe_url,
    )


def test_render_message_substitutes_known_placeholders() -> None:
    result = render_message(render_request())

    assert isinstance(result, Ok)
    message = result.value
    assert message.subject == "Hello Jane"
    assert "Hi Jane Doe at Acme." in message.text_body
    assert message.to == EmailAddress("jane@example.com")
    assert message.from_address == EmailAddress("sender@send.example.com")
    assert message.reply_to == EmailAddress("reply@example.com")


def test_render_message_always_adds_footer_and_headers() -> None:
    result = render_message(render_request())

    assert isinstance(result, Ok)
    message = result.value
    assert POSTAL_ADDRESS in message.text_body
    assert COMPANY_NAME in message.text_body
    assert UNSUBSCRIBE_URL in message.text_body
    assert UNSUBSCRIBE_URL in message.html_body
    assert POSTAL_ADDRESS in message.html_body
    assert ("List-Unsubscribe", f"<{UNSUBSCRIBE_URL}>") in message.headers
    assert ("List-Unsubscribe-Post", "List-Unsubscribe=One-Click") in message.headers


def test_render_message_escapes_html_in_client_text() -> None:
    recipient = NewRecipient(
        EmailAddress("jane@example.com"),
        ListType.COLD,
        "<script>alert(1)</script>",
        "Doe",
        "Acme & Sons",
    )
    result = render_message(
        render_request(body="Hi {{first_name}} from {{company}}", recipient=recipient)
    )

    assert isinstance(result, Ok)
    assert "<script>" not in result.value.html_body
    assert "&lt;script&gt;" in result.value.html_body
    assert "Acme &amp; Sons" in result.value.html_body
    assert "<script>alert(1)</script>" in result.value.text_body


def test_render_message_rejects_unknown_placeholder() -> None:
    result = render_message(render_request(body="Hi {{firstname}}"))

    assert result == Err(
        RenderFailure(RenderErrorKind.UNKNOWN_PLACEHOLDER, "firstname")
    )


def test_render_message_rejects_malformed_placeholder() -> None:
    result = render_message(render_request(body="Hi {{first_name}"))

    assert result == Err(RenderFailure(RenderErrorKind.MALFORMED_PLACEHOLDER))


def test_render_message_rejects_empty_subject() -> None:
    result = render_message(render_request(subject="  "))

    assert result == Err(RenderFailure(RenderErrorKind.EMPTY_SUBJECT))


def test_render_message_rejects_subject_header_injection() -> None:
    recipient = NewRecipient(
        EmailAddress("jane@example.com"),
        ListType.COLD,
        "Jane\r\nBcc: victim@example.com",
    )
    result = render_message(render_request(recipient=recipient))

    assert result == Err(RenderFailure(RenderErrorKind.SUBJECT_HEADER_INJECTION))


def test_render_message_rejects_missing_postal_address() -> None:
    identity = SenderIdentity(
        EmailAddress("sender@send.example.com"),
        EmailAddress("reply@example.com"),
        COMPANY_NAME,
        "  ",
    )
    request = RenderRequest(
        "Subject",
        "Body",
        NewRecipient(EmailAddress("jane@example.com"), ListType.COLD),
        identity,
        UNSUBSCRIBE_URL,
    )

    assert render_message(request) == Err(
        RenderFailure(RenderErrorKind.MISSING_POSTAL_ADDRESS)
    )


def test_render_message_rejects_non_https_unsubscribe_url() -> None:
    result = render_message(
        render_request(unsubscribe_url="http://mailer.example.com/unsubscribe/t")
    )

    assert result == Err(RenderFailure(RenderErrorKind.INVALID_UNSUBSCRIBE_URL))


def test_validate_template_accepts_known_placeholders() -> None:
    result = validate_template("Hi {{first_name}}", "At {{company}}")

    assert isinstance(result, Ok)


def test_validate_template_rejects_unknown_placeholder_in_subject() -> None:
    result = validate_template("Hi {{name}}", "Body")

    assert result == Err(RenderFailure(RenderErrorKind.UNKNOWN_PLACEHOLDER, "name"))


def test_rendered_message_cannot_be_constructed_directly() -> None:
    from mailer.domain.rendering import RenderedMessage

    with pytest.raises(ProgrammerError):
        RenderedMessage(
            EmailAddress("jane@example.com"),
            EmailAddress("sender@send.example.com"),
            "",
            EmailAddress("reply@example.com"),
            "Subject",
            "Body without footer",
            "<p>Body</p>",
            (),
        )
