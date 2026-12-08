import pytest
from tests.fakes.messages import address, rendered_message, transactional_message

from mailer.domain.errors import Err, ErrorClass, Ok, SendError
from mailer.domain.values import ProviderMessageId
from mailer.infra.mail.fake_gateway import FakeGatewayCrash, FakeMailGateway

TRANSIENT_ERROR = SendError(ErrorClass.TRANSIENT, "Throttling", "Slow down")
PERMANENT_ERROR = SendError(ErrorClass.PERMANENT, "MessageRejected", "Bad address")
CONFIGURATION_ERROR = SendError(
    ErrorClass.CONFIGURATION, "SendingPausedException", "Paused"
)


def test_fake_gateway_records_messages_in_order() -> None:
    gateway = FakeMailGateway()
    first = rendered_message("first@example.com")
    second = rendered_message("second@example.com")

    gateway.send(first)
    gateway.send(second)

    assert gateway.messages == [first, second]


def test_fake_gateway_returns_deterministic_provider_ids() -> None:
    gateway = FakeMailGateway()

    first = gateway.send(rendered_message("first@example.com"))
    second = gateway.send(rendered_message("second@example.com"))

    assert first == Ok(ProviderMessageId("fake-000001"))
    assert second == Ok(ProviderMessageId("fake-000002"))


def test_fake_gateway_consumes_programmed_outcomes_in_order() -> None:
    gateway = FakeMailGateway(
        outcomes=[Err(TRANSIENT_ERROR), Ok(ProviderMessageId("programmed-1"))]
    )

    first = gateway.send(rendered_message())
    second = gateway.send(rendered_message())
    third = gateway.send(rendered_message())

    assert first == Err(TRANSIENT_ERROR)
    assert second == Ok(ProviderMessageId("programmed-1"))
    assert third == Ok(ProviderMessageId("fake-000001"))


def test_fake_gateway_program_appends_outcomes() -> None:
    gateway = FakeMailGateway()
    gateway.program([Err(PERMANENT_ERROR)])
    gateway.program([Err(CONFIGURATION_ERROR)])

    assert gateway.send(rendered_message()) == Err(PERMANENT_ERROR)
    assert gateway.send(rendered_message()) == Err(CONFIGURATION_ERROR)


def test_fake_gateway_fail_next_fails_once() -> None:
    gateway = FakeMailGateway()
    gateway.fail_next(TRANSIENT_ERROR)

    assert gateway.send(rendered_message()) == Err(TRANSIENT_ERROR)
    assert gateway.send(rendered_message()) == Ok(ProviderMessageId("fake-000001"))


def test_fake_gateway_default_result_repeats() -> None:
    gateway = FakeMailGateway(default_result=Err(CONFIGURATION_ERROR))

    assert gateway.send(rendered_message()) == Err(CONFIGURATION_ERROR)
    assert gateway.send(rendered_message()) == Err(CONFIGURATION_ERROR)


def test_fake_gateway_fail_for_recipient_is_persistent() -> None:
    gateway = FakeMailGateway()
    gateway.fail_for(address("blocked@example.com"), PERMANENT_ERROR)

    blocked = rendered_message("blocked@example.com")
    allowed = rendered_message("allowed@example.com")

    assert gateway.send(blocked) == Err(PERMANENT_ERROR)
    assert gateway.send(blocked) == Err(PERMANENT_ERROR)
    assert gateway.send(allowed) == Ok(ProviderMessageId("fake-000001"))


def test_fake_gateway_recipient_failure_does_not_consume_queue() -> None:
    gateway = FakeMailGateway(outcomes=[Ok(ProviderMessageId("queued-1"))])
    gateway.fail_for(address("blocked@example.com"), PERMANENT_ERROR)

    assert gateway.send(rendered_message("blocked@example.com")) == Err(PERMANENT_ERROR)
    assert gateway.send(rendered_message("allowed@example.com")) == Ok(
        ProviderMessageId("queued-1")
    )


def test_fake_gateway_sent_messages_exclude_failures() -> None:
    gateway = FakeMailGateway(outcomes=[Err(TRANSIENT_ERROR)])
    failed = rendered_message("first@example.com")
    delivered = rendered_message("second@example.com")

    gateway.send(failed)
    gateway.send(delivered)

    assert gateway.messages == [failed, delivered]
    assert gateway.sent_messages == (delivered,)


def test_fake_gateway_crash_next_raises_before_delivery() -> None:
    gateway = FakeMailGateway()
    gateway.crash_next()
    message = rendered_message()

    with pytest.raises(FakeGatewayCrash):
        gateway.send(message)

    assert gateway.messages == [message]
    assert gateway.sent_messages == ()
    assert gateway.send(message) == Ok(ProviderMessageId("fake-000001"))


def test_fake_gateway_crash_after_delivery_records_delivery() -> None:
    gateway = FakeMailGateway()
    gateway.crash_after_delivery_next()
    message = rendered_message()

    with pytest.raises(FakeGatewayCrash):
        gateway.send(message)

    assert gateway.messages == [message]
    assert gateway.sent_messages == (message,)


def test_fake_gateway_identity_status_is_verified() -> None:
    gateway = FakeMailGateway()

    result = gateway.identity_status(address("sender@send.example.com"))

    assert isinstance(result, Ok)
    assert result.value.identity == "sender@send.example.com"
    assert result.value.verified_for_sending is True
    assert result.value.dkim_status == "SUCCESS"
    assert result.value.is_fake is True


def test_fake_gateway_account_status_is_production() -> None:
    gateway = FakeMailGateway()

    result = gateway.account_status()

    assert isinstance(result, Ok)
    assert result.value.production_access is True
    assert result.value.sending_enabled is True
    assert result.value.is_fake is True


def test_fake_gateway_accepts_transactional_message() -> None:
    gateway = FakeMailGateway()
    message = transactional_message()

    result = gateway.send(message)

    assert result == Ok(ProviderMessageId("fake-000001"))
    assert gateway.messages == [message]
    assert gateway.sent_messages == (message,)
