from dataclasses import replace
from datetime import datetime

from mailer.domain.ses_setup import SesWizardState, SimulatorKind
from mailer.domain.user_config import UserConfig


def simulator_done(state: SesWizardState, kind: SimulatorKind) -> bool:
    done = {
        SimulatorKind.SUCCESS: state.simulator_success_at,
        SimulatorKind.BOUNCE: state.simulator_bounce_at,
        SimulatorKind.COMPLAINT: state.simulator_complaint_at,
    }
    return done[kind] is not None


def mark_simulator_done(
    state: SesWizardState, kind: SimulatorKind, now: datetime
) -> SesWizardState:
    if kind is SimulatorKind.SUCCESS:
        return replace(state, simulator_success_at=now, simulator_error_code="")
    if kind is SimulatorKind.BOUNCE:
        return replace(state, simulator_bounce_at=now, simulator_error_code="")
    return replace(state, simulator_complaint_at=now, simulator_error_code="")


def simulator_body(config: UserConfig, kind: SimulatorKind) -> str:
    return (
        f"This is an Amazon SES setup test from {config.business_name}. "
        f"It was sent to the SES mailbox simulator ({kind.value}) to prove "
        "sending works before the first real campaign. Simulator mail does "
        "not reach a real inbox and does not count toward sending quota or "
        f"bounce and complaint rates.\n\n{config.business_name}\n"
        f"{config.postal_address}\n"
    )
