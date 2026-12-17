from dataclasses import FrozenInstanceError

import pytest
from tests.fakes.messages import address, rendered_message, transactional_message

from mailer.domain.errors import Err, Ok, ProgrammerError
from mailer.domain.ports import OutgoingMessage
from mailer.domain.transactional import (
    TransactionalErrorKind,
    TransactionalFailure,
    TransactionalMessage,
    TransactionalRequest,
    build_transactional_message,
)
from mailer.domain.values import EmailAddress


def request(
    subject: str = "Your sign-in code",
    text_body: str = "Your sign-in code is 123456.",
    html_body: str | None = None,
) -> TransactionalRequest:
    return TransactionalRequest(
        address("jane@example.com"),
        address("sender@send.example.com"),
        address("reply@example.com"),
        subject,
        text_body,
        html_body,
    )


def test_build_transactional_message_accepts_text_only() -> None:
    result = build_transactional_message(request())

    assert isinstance(result, Ok)
    message = result.value
    assert message.to == EmailAddress("jane@example.com")
    assert message.from_address == EmailAddress("sender@send.example.com")
    assert message.reply_to == EmailAddress("reply@example.com")
    assert message.subject == "Your sign-in code"
    assert message.text_body == "Your sign-in code is 123456."
    assert message.html_body is None


def test_build_transactional_message_accepts_html_body() -> None:
    result = build_transactional_message(
        request(html_body="<p>Your sign-in code is 123456.</p>")
    )

    assert isinstance(result, Ok)
    assert result.value.html_body == "<p>Your sign-in code is 123456.</p>"


def test_build_transactional_message_strips_subject() -> None:
    result = build_transactional_message(request(subject="  Your sign-in code  "))

    assert isinstance(result, Ok)
    assert result.value.subject == "Your sign-in code"


def test_build_transactional_message_normalizes_addresses() -> None:
    mixed_case = TransactionalRequest(
        EmailAddress("Jane@Example.COM"),
        EmailAddress("Sender@Send.Example.COM"),
        EmailAddress("Reply@Example.COM"),
        "Your sign-in code",
        "Your sign-in code is 123456.",
    )

    result = build_transactional_message(mixed_case)

    assert isinstance(result, Ok)
    assert result.value.to == EmailAddress("jane@example.com")
    assert result.value.from_address == EmailAddress("sender@send.example.com")
    assert result.value.reply_to == EmailAddress("reply@example.com")


def test_transactional_message_has_no_unsubscribe_headers() -> None:
    message = transactional_message()

    assert not hasattr(message, "headers")


def test_transactional_message_is_frozen() -> None:
    message = transactional_message()

    with pytest.raises(FrozenInstanceError):
        message.subject = "Changed"  # type: ignore[misc]


def test_transactional_message_cannot_be_constructed_directly() -> None:
    with pytest.raises(ProgrammerError):
        TransactionalMessage(
            address("jane@example.com"),
            address("sender@send.example.com"),
            "",
            address("reply@example.com"),
            "Your sign-in code",
            "Your sign-in code is 123456.",
            None,
        )


def test_build_transactional_message_rejects_empty_subject() -> None:
    result = build_transactional_message(request(subject="   "))

    assert result == Err(TransactionalFailure(TransactionalErrorKind.EMPTY_SUBJECT))


@pytest.mark.parametrize(
    "subject",
    ["Code\r\nBcc: victim@example.com", "Code\nBcc: victim@example.com", "Code\x01"],
)
def test_build_transactional_message_rejects_unsafe_subject(subject: str) -> None:
    result = build_transactional_message(request(subject=subject))

    assert result == Err(
        TransactionalFailure(TransactionalErrorKind.SUBJECT_HEADER_INJECTION)
    )


def test_build_transactional_message_rejects_empty_text_body() -> None:
    result = build_transactional_message(request(text_body="  \n  "))

    assert result == Err(TransactionalFailure(TransactionalErrorKind.EMPTY_TEXT_BODY))


def test_build_transactional_message_rejects_empty_html_body() -> None:
    result = build_transactional_message(request(html_body="   "))

    assert result == Err(TransactionalFailure(TransactionalErrorKind.EMPTY_HTML_BODY))


@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("to", ("not-an-address", "sender@send.example.com", "reply@example.com")),
        ("from_address", ("jane@example.com", "sender@", "reply@example.com")),
        ("reply_to", ("jane@example.com", "sender@send.example.com", "reply@")),
    ],
)
def test_build_transactional_message_rejects_invalid_addresses(
    field: str, values: tuple[str, str, str]
) -> None:
    invalid = TransactionalRequest(
        EmailAddress(values[0]),
        EmailAddress(values[1]),
        EmailAddress(values[2]),
        "Your sign-in code",
        "Your sign-in code is 123456.",
    )

    result = build_transactional_message(invalid)

    assert result == Err(
        TransactionalFailure(TransactionalErrorKind.INVALID_ADDRESS, field)
    )


def test_outgoing_message_accepts_rendered_and_transactional() -> None:
    rendered: OutgoingMessage = rendered_message()
    transactional: OutgoingMessage = transactional_message()

    assert rendered.subject == "Hello Jane"
    assert transactional.subject == "Your sign-in code"
