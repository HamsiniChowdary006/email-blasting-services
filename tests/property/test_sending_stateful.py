from hypothesis import settings
from hypothesis.stateful import run_state_machine_as_test
from tests.property.sending_machine import SendingMachine


def test_sending_stateful_invariants() -> None:
    run_state_machine_as_test(  # type: ignore[no-untyped-call]
        SendingMachine,
        settings=settings(max_examples=25, stateful_step_count=40, deadline=None),
    )
