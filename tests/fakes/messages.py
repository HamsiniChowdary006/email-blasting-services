from mailer.domain.errors import Ok
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.rendering import (
    RenderedMessage,
    RenderRequest,
    SenderIdentity,
    render_message,
)
from mailer.domain.transactional import (
    TransactionalMessage,
    TransactionalRequest,
    build_transactional_message,
)
from mailer.domain.values import EmailAddress, email_address

UNSUBSCRIBE_URL = "https://mailer.example.com/unsubscribe/token123"
POSTAL_ADDRESS = "1 Main Street, Springfield, IL 62701"
COMPANY_NAME = "Claims Co"
SENDER_ADDRESS = "sender@send.example.com"
REPLY_TO_ADDRESS = "reply@example.com"
RECIPIENT_ADDRESS = "jane@example.com"


def address(raw_value: str) -> EmailAddress:
    result = email_address(raw_value)
    assert isinstance(result, Ok)
    return result.value


def sender_identity() -> SenderIdentity:
    return SenderIdentity(
        address(SENDER_ADDRESS),
        address(REPLY_TO_ADDRESS),
        COMPANY_NAME,
        POSTAL_ADDRESS,
    )


def rendered_message(recipient: str = RECIPIENT_ADDRESS) -> RenderedMessage:
    result = render_message(
        RenderRequest(
            "Hello {{first_name}}",
            "Hi {{first_name}}, your claim update is ready.",
            NewRecipient(address(recipient), ListType.COLD, "Jane", "Doe", "Acme"),
            sender_identity(),
            UNSUBSCRIBE_URL,
        )
    )
    assert isinstance(result, Ok)
    return result.value


def transactional_message(
    recipient: str = RECIPIENT_ADDRESS,
    html_body: str | None = None,
) -> TransactionalMessage:
    result = build_transactional_message(
        TransactionalRequest(
            address(recipient),
            address(SENDER_ADDRESS),
            address(REPLY_TO_ADDRESS),
            "Your sign-in code",
            "Your sign-in code is 123456.",
            html_body,
        )
    )
    assert isinstance(result, Ok)
    return result.value
