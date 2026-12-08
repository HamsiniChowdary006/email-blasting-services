from hypothesis import given, settings
from hypothesis import strategies as st

from mailer.domain.errors import Ok
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.rendering import RenderRequest, SenderIdentity, render_message
from mailer.domain.values import EmailAddress

UNSUBSCRIBE_URL = "https://mailer.example.com/unsubscribe/abc.def"
POSTAL_ADDRESS = "1 Main Street, Springfield, IL 62701"
COMPANY_NAME = "Claims Co"

field_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cc", "Cs"), max_codepoint=0x2FFF),
    max_size=40,
)
body_text = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cc", "Cs"),
        blacklist_characters="{}",
        max_codepoint=0x2FFF,
    ),
    min_size=1,
    max_size=200,
)


@given(first=field_text, last=field_text, company=field_text, body=body_text)
@settings(max_examples=80)
def test_every_rendered_message_has_footer_link_and_headers(
    first: str, last: str, company: str, body: str
) -> None:
    recipient = NewRecipient(
        EmailAddress("jane@example.com"), ListType.COLD, first, last, company
    )
    identity = SenderIdentity(
        EmailAddress("sender@send.example.com"),
        EmailAddress("reply@example.com"),
        COMPANY_NAME,
        POSTAL_ADDRESS,
    )
    request = RenderRequest(
        "Hello {{first_name}}",
        body + " {{first_name}} {{last_name}} {{company}}",
        recipient,
        identity,
        UNSUBSCRIBE_URL,
    )

    result = render_message(request)

    assert isinstance(result, Ok)
    message = result.value
    assert POSTAL_ADDRESS in message.text_body
    assert UNSUBSCRIBE_URL in message.text_body
    assert UNSUBSCRIBE_URL in message.html_body
    assert ("List-Unsubscribe", f"<{UNSUBSCRIBE_URL}>") in message.headers
    assert ("List-Unsubscribe-Post", "List-Unsubscribe=One-Click") in message.headers
    assert "{{" not in message.text_body
    assert "\r" not in message.subject
    assert "\n" not in message.subject
