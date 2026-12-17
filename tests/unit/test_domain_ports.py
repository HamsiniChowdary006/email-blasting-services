from typing import cast

import pytest

from mailer.domain.errors import Ok, ProgrammerError
from mailer.domain.ports import (
    Clock,
    LicenseProvider,
    LicenseStatus,
    MailGateway,
    RenderedMessage,
    Rng,
    SecretSource,
)
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.rendering import RenderRequest, SenderIdentity, render_message
from mailer.domain.values import EmailAddress

UNSUBSCRIBE_URL = "https://mailer.example.com/unsubscribe/abc.def"


def rendered_message() -> RenderedMessage:
    address = EmailAddress("person@example.com")
    result = render_message(
        RenderRequest(
            "Subject",
            "Text",
            NewRecipient(address, ListType.COLD),
            SenderIdentity(
                address, address, "Claims Co", "1 Main Street, Springfield, IL 62701"
            ),
            UNSUBSCRIBE_URL,
        )
    )
    assert isinstance(result, Ok)
    return result.value


def test_rendered_message_keeps_all_message_parts() -> None:
    message = rendered_message()

    assert message.to == EmailAddress("person@example.com")
    assert message.headers[0] == ("List-Unsubscribe", f"<{UNSUBSCRIBE_URL}>")
    assert UNSUBSCRIBE_URL in message.text_body


def test_rendered_message_cannot_be_built_without_rendering() -> None:
    address = EmailAddress("person@example.com")

    with pytest.raises(ProgrammerError):
        RenderedMessage(address, address, "", address, "", "", "", ())


def test_license_status_has_active_and_suspended_values() -> None:
    assert {status.value for status in LicenseStatus} == {"active", "suspended"}


def test_protocol_method_signatures_are_callable() -> None:
    message = rendered_message()
    clock = cast(Clock, object())
    rng = cast(Rng, object())
    secret_source = cast(SecretSource, object())
    mail_gateway = cast(MailGateway, object())
    license_provider = cast(LicenseProvider, object())

    assert Clock.now(clock) is None
    assert Rng.randint(rng, 1, 2) is None
    assert Rng.uniform(rng, 1.0, 2.0) is None
    assert Rng.shuffled(rng, ["item"]) is None
    assert SecretSource.token_bytes(secret_source, 1) is None
    assert SecretSource.numeric_code(secret_source, 1) is None
    assert MailGateway.send(mail_gateway, message) is None
    assert LicenseProvider.status(license_provider) is None
