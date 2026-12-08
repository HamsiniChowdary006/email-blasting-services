import pytest

from mailer.config import ConfigurationError, Settings, load_settings
from mailer.domain.errors import Ok
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.rendering import RenderRequest, SenderIdentity, render_message
from mailer.domain.values import EmailAddress, email_address
from mailer.infra.mail.ses_gateway import SesMailGateway, build_ses_gateway

pytestmark = pytest.mark.manual

SIMULATOR_ADDRESSES = (
    "success@simulator.amazonses.com",
    "bounce@simulator.amazonses.com",
    "complaint@simulator.amazonses.com",
    "suppressionlist@simulator.amazonses.com",
)


def settings_or_skip() -> Settings:
    try:
        return load_settings()
    except ConfigurationError:
        pytest.skip("Manual SES contract test needs configured settings.")


def simulator_address(raw_value: str) -> EmailAddress:
    result = email_address(raw_value)
    assert isinstance(result, Ok)
    return result.value


def gateway_or_skip(settings: Settings) -> SesMailGateway:
    gateway = build_ses_gateway(settings.aws_region)
    identity = gateway.identity_status(settings.sender_address)
    if not isinstance(identity, Ok):
        pytest.skip("Manual SES contract test needs a verified sender identity.")
    assert identity.value.verified_for_sending
    return gateway


@pytest.mark.parametrize("recipient", SIMULATOR_ADDRESSES)
def test_ses_simulator_accepts_rendered_message(recipient: str) -> None:
    settings = settings_or_skip()
    gateway = gateway_or_skip(settings)
    unsubscribe_url = f"{settings.public_base_url}/unsubscribe/manual-contract"
    rendered = render_message(
        RenderRequest(
            "Manual SES contract test",
            "This message verifies the SES gateway contract.",
            NewRecipient(simulator_address(recipient), ListType.OPT_IN),
            SenderIdentity(
                settings.sender_address,
                settings.reply_to_address,
                settings.company_name,
                settings.postal_address,
            ),
            unsubscribe_url,
        )
    )
    assert isinstance(rendered, Ok)

    result = gateway.send(rendered.value)

    assert isinstance(result, Ok)
    assert result.value
