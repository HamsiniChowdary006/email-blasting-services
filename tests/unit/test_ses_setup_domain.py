from datetime import UTC, datetime

import pytest
from tests.fakes.ses_setup import (
    ACCESS_DENIED,
    NOT_FOUND,
    THROTTLED,
    account_snapshot,
    identity_snapshot,
)
from tests.fakes.user_config import sample_user_config

from mailer.domain.errors import Err, Ok
from mailer.domain.ses_setup import (
    LiveChecks,
    SesWizardState,
    StepState,
    WizardStep,
)
from mailer.domain.ses_wizard_assessment import assess_steps

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
CONFIG = sample_user_config(daily_cap="250", ses_access_key_id="AKIAEXAMPLE1234567")
EXPECTED_MONTHLY = 5500


def state(**overrides: object) -> SesWizardState:
    values: dict[str, object] = {
        "current_step": 1,
        "region": "us-east-1",
        "sending_subdomain": "send.example.com",
        "test_inbox": "tester@example.org",
        "website_url": "https://example.com",
    }
    values.update(overrides)
    return SesWizardState(**values)  # type: ignore[arg-type]


def checks(**overrides: object) -> LiveChecks:
    values: dict[str, object] = {
        "subdomain": Ok(identity_snapshot("send.example.com")),
        "sign_in": Ok(identity_snapshot("client@example.com")),
        "test_inbox": Ok(identity_snapshot("tester@example.org")),
        "account": Ok(account_snapshot()),
    }
    values.update(overrides)
    return LiveChecks(**values)  # type: ignore[arg-type]


def assessment(
    wizard_state: SesWizardState,
    live: LiveChecks,
    step: WizardStep,
    secret_stored: bool = True,
) -> tuple[StepState, str]:
    result = assess_steps(wizard_state, CONFIG, secret_stored, live)
    found = next(item for item in result if item.step is step)
    return found.state, found.detail


def test_all_steps_done_when_live_checks_pass() -> None:
    done_state = state(
        production_requested_at=NOW,
        simulator_success_at=NOW,
        simulator_bounce_at=NOW,
        simulator_complaint_at=NOW,
    )

    result = assess_steps(done_state, CONFIG, True, checks())

    assert [item.step for item in result] == list(WizardStep)
    assert all(item.state is StepState.DONE for item in result)


def test_region_step_done_from_saved_config_and_todo_without_any_region() -> None:
    assert assessment(state(region=""), checks(), WizardStep.REGION)[0] is (
        StepState.DONE
    )
    result = assess_steps(SesWizardState(), None, False, LiveChecks())
    region = next(item for item in result if item.step is WizardStep.REGION)
    assert (region.state, region.detail) == (StepState.NOT_STARTED, "region_missing")


@pytest.mark.parametrize(
    ("live", "expected_state", "expected_detail"),
    [
        (LiveChecks(), StepState.NOT_STARTED, "awaiting_credentials"),
        (
            checks(subdomain=Err(NOT_FOUND)),
            StepState.ATTENTION,
            "identity_not_found",
        ),
        (
            checks(subdomain=Err(ACCESS_DENIED)),
            StepState.ATTENTION,
            "credentials_rejected",
        ),
        (
            checks(subdomain=Err(THROTTLED)),
            StepState.ATTENTION,
            "check_unavailable",
        ),
        (
            checks(
                subdomain=Ok(
                    identity_snapshot(
                        "send.example.com",
                        verified=False,
                        verification_status="PENDING",
                        dkim_status="PENDING",
                    )
                )
            ),
            StepState.ATTENTION,
            "identity_pending",
        ),
        (
            checks(
                subdomain=Ok(
                    identity_snapshot(
                        "send.example.com",
                        verified=False,
                        verification_status="FAILED",
                        dkim_status="FAILED",
                    )
                )
            ),
            StepState.ATTENTION,
            "identity_failed",
        ),
        (
            checks(
                subdomain=Ok(
                    identity_snapshot("send.example.com", dkim_status="PENDING")
                )
            ),
            StepState.ATTENTION,
            "dkim_pending",
        ),
        (
            checks(
                subdomain=Ok(
                    identity_snapshot("send.example.com", dkim_status="FAILED")
                )
            ),
            StepState.ATTENTION,
            "dkim_failed",
        ),
        (
            checks(
                subdomain=Ok(
                    identity_snapshot("send.example.com", dkim_status="NOT_STARTED")
                )
            ),
            StepState.ATTENTION,
            "dkim_not_started",
        ),
    ],
)
def test_subdomain_step_states(
    live: LiveChecks, expected_state: StepState, expected_detail: str
) -> None:
    assert assessment(state(), live, WizardStep.SUBDOMAIN) == (
        expected_state,
        expected_detail,
    )


def test_subdomain_step_todo_until_subdomain_chosen() -> None:
    no_config = assess_steps(
        SesWizardState(region="us-east-1"), None, False, LiveChecks()
    )
    found = next(item for item in no_config if item.step is WizardStep.SUBDOMAIN)
    assert (found.state, found.detail) == (StepState.NOT_STARTED, "subdomain_missing")


@pytest.mark.parametrize(
    ("wizard_state", "live", "expected_state", "expected_detail"),
    [
        (
            state(test_inbox=""),
            checks(account=Ok(account_snapshot(production=False))),
            StepState.NOT_STARTED,
            "test_inbox_missing",
        ),
        (
            state(),
            LiveChecks(),
            StepState.NOT_STARTED,
            "awaiting_credentials",
        ),
        (
            state(),
            checks(
                sign_in=Err(NOT_FOUND),
                account=Ok(account_snapshot(production=False)),
            ),
            StepState.ATTENTION,
            "inbox_not_verified",
        ),
        (
            state(),
            checks(
                test_inbox=Ok(
                    identity_snapshot(
                        "tester@example.org",
                        verified=False,
                        verification_status="PENDING",
                    )
                ),
                account=Ok(account_snapshot(production=False)),
            ),
            StepState.ATTENTION,
            "inbox_pending",
        ),
        (
            state(),
            checks(sign_in=Err(NOT_FOUND)),
            StepState.DONE,
            "production_inboxes",
        ),
    ],
)
def test_test_inbox_step_states(
    wizard_state: SesWizardState,
    live: LiveChecks,
    expected_state: StepState,
    expected_detail: str,
) -> None:
    assert assessment(wizard_state, live, WizardStep.TEST_INBOXES) == (
        expected_state,
        expected_detail,
    )


@pytest.mark.parametrize(
    ("wizard_state", "live", "expected_state", "expected_detail"),
    [
        (state(), LiveChecks(), StepState.NOT_STARTED, "awaiting_credentials"),
        (
            state(production_requested_at=NOW),
            LiveChecks(),
            StepState.NOT_STARTED,
            "requested_awaiting_credentials",
        ),
        (
            state(),
            checks(account=Ok(account_snapshot(production=False))),
            StepState.ATTENTION,
            "sandbox_not_requested",
        ),
        (
            state(production_requested_at=NOW),
            checks(account=Ok(account_snapshot(production=False))),
            StepState.ATTENTION,
            "sandbox_requested",
        ),
        (
            state(),
            checks(
                account=Ok(
                    account_snapshot(sending_enabled=False, enforcement_status="PAUSED")
                )
            ),
            StepState.ATTENTION,
            "sending_disabled",
        ),
        (
            state(),
            checks(account=Ok(account_snapshot(max_24_hour_send=200.0))),
            StepState.ATTENTION,
            "quota_below_cap",
        ),
        (
            state(),
            checks(account=Ok(account_snapshot(max_24_hour_send=None))),
            StepState.DONE,
            "production",
        ),
        (
            state(),
            checks(account=Err(ACCESS_DENIED)),
            StepState.ATTENTION,
            "credentials_rejected",
        ),
    ],
)
def test_production_step_states(
    wizard_state: SesWizardState,
    live: LiveChecks,
    expected_state: StepState,
    expected_detail: str,
) -> None:
    assert assessment(wizard_state, live, WizardStep.PRODUCTION) == (
        expected_state,
        expected_detail,
    )


def test_credentials_step_states() -> None:
    no_key = sample_user_config()
    result = assess_steps(state(), no_key, False, checks())
    found = next(item for item in result if item.step is WizardStep.CREDENTIALS)
    assert (found.state, found.detail) == (StepState.NOT_STARTED, "credentials_missing")

    assert assessment(state(), checks(), WizardStep.CREDENTIALS, False) == (
        StepState.ATTENTION,
        "secret_missing",
    )
    assert assessment(
        state(), checks(account=Err(ACCESS_DENIED)), WizardStep.CREDENTIALS
    ) == (StepState.ATTENTION, "credentials_rejected")
    assert assessment(
        state(), checks(account=Err(THROTTLED)), WizardStep.CREDENTIALS
    ) == (StepState.ATTENTION, "check_unavailable")
    no_config = assess_steps(state(), None, False, LiveChecks())
    found = next(item for item in no_config if item.step is WizardStep.CREDENTIALS)
    assert (found.state, found.detail) == (StepState.NOT_STARTED, "settings_missing")


def test_simulator_step_states() -> None:
    assert assessment(state(), checks(), WizardStep.SIMULATOR) == (
        StepState.NOT_STARTED,
        "simulator_not_run",
    )
    assert assessment(
        state(simulator_success_at=NOW), checks(), WizardStep.SIMULATOR
    ) == (StepState.ATTENTION, "simulator_partial")
    assert assessment(
        state(simulator_error_code="SesNotConfigured"), checks(), WizardStep.SIMULATOR
    ) == (StepState.ATTENTION, "simulator_failed")
