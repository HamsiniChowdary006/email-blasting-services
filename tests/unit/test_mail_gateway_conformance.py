from tests.fakes.messages import rendered_message, transactional_message
from tests.fakes.ses import StubSesClient

from mailer.domain.errors import Ok
from mailer.domain.ports import MailGateway
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import SesMailGateway


def gateways() -> tuple[MailGateway, MailGateway]:
    fake: MailGateway = FakeMailGateway()
    ses: MailGateway = SesMailGateway(StubSesClient())
    return fake, ses


def test_both_gateways_send_rendered_messages() -> None:
    for gateway in gateways():
        result = gateway.send(rendered_message())

        assert isinstance(result, Ok)


def test_both_gateways_send_transactional_messages() -> None:
    for gateway in gateways():
        result = gateway.send(transactional_message())

        assert isinstance(result, Ok)


def test_both_gateways_send_text_only_transactional_messages() -> None:
    for gateway in gateways():
        result = gateway.send(transactional_message(html_body=None))

        assert isinstance(result, Ok)
