from typing import cast

from mailer.domain.ports import (
    Clock,
    LicenseProvider,
    LicenseStatus,
    MailGateway,
    RenderedMessage,
    Rng,
    SecretSource,
)
from mailer.domain.values import EmailAddress


def test_rendered_message_keeps_all_message_parts() -> None:
    address = EmailAddress("person@example.com")
    message = RenderedMessage(
        to=address,
        from_address=address,
        reply_to=address,
        subject="Subject",
        text_body="Text",
        html_body="<p>Text</p>",
        headers=(("List-Unsubscribe", "https://mailer.example.com/unsubscribe"),),
    )

    assert message.to is address
    assert message.headers[0][0] == "List-Unsubscribe"


def test_license_status_has_active_and_suspended_values() -> None:
    assert {status.value for status in LicenseStatus} == {"active", "suspended"}


def test_protocol_method_signatures_are_callable() -> None:
    address = EmailAddress("person@example.com")
    message = RenderedMessage(address, address, address, "", "", "", ())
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
