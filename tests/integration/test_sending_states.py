from datetime import timedelta
from pathlib import Path

import pytest
from tests.fakes.messages import transactional_message
from tests.fakes.sending import (
    START,
    SendingEnv,
    SendingEnvOptions,
    add_scheduled_campaign,
    campaign_recipients,
    emails,
    make_sending_env,
    scheduler_config,
)

from mailer.application.sending import send_transactional, startup_recovery, tick
from mailer.domain.errors import ErrorClass, Ok, SendError
from mailer.domain.records import (
    LicenseStatus,
)
from mailer.domain.states import RecipientStatus
from mailer.infra.mail.fake_gateway import FakeGatewayCrash

TRANSIENT = SendError(ErrorClass.TRANSIENT, "Throttling", "Slow down")
PERMANENT = SendError(ErrorClass.PERMANENT, "MessageRejected", "Bad address")
CONFIGURATION = SendError(ErrorClass.CONFIGURATION, "SendingPausedException", "Paused")


def test_startup_recovery_marks_sending_needs_review_and_never_resends(
    tmp_path: Path,
) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        env.gateway.crash_after_delivery_next()
        with pytest.raises(FakeGatewayCrash):
            tick(env.deps)
        sending_row = campaign_recipients(env, campaign_id)[0]
        recovered = startup_recovery(env.deps)
        review_row = campaign_recipients(env, campaign_id)[0]
        env.clock.value = START + timedelta(hours=1)
        report = tick(env.deps)
        resolved = env.recipients.resolve_needs_review(
            review_row.id, RecipientStatus.SENT, env.clock.value
        )
        final = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert sending_row.status is RecipientStatus.SENDING
    assert recovered == 1
    assert review_row.status is RecipientStatus.NEEDS_REVIEW
    assert report.claimed == 0
    assert resolved is True
    assert final.status is RecipientStatus.SENT
    assert len(env.gateway.sent_messages) == 1
    assert len(env.gateway.messages) == 1


def test_crash_before_delivery_can_be_resent_after_review(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        env.gateway.crash_next()
        with pytest.raises(FakeGatewayCrash):
            tick(env.deps)
        startup_recovery(env.deps)
        row = campaign_recipients(env, campaign_id)[0]
        env.recipients.resolve_needs_review(
            row.id, RecipientStatus.SCHEDULED, START, START
        )
        report = tick(env.deps)
        final = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert report.sent == 1
    assert final.status is RecipientStatus.SENT
    assert len(env.gateway.sent_messages) == 1


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("paused", "paused"),
        ("guard", "paused_by_guard"),
        ("suspended", "license_suspended"),
    ],
)
def test_tick_is_idle_when_sending_is_blocked(
    tmp_path: Path, setup: str, reason: str
) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        block_sending(env, setup)
        report = tick(env.deps)
        row = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert report.claimed == 0
    assert report.idle_reason == reason
    assert row.status is RecipientStatus.SCHEDULED
    assert env.gateway.messages == []


def block_sending(env: SendingEnv, setup: str) -> None:
    if setup == "paused":
        env.app_state.set_paused(True)
    elif setup == "guard":
        env.app_state.set_paused_by_guard(True)
    else:
        env.app_state.set_license(LicenseStatus.SUSPENDED, "test", START)


def test_render_failure_fails_recipient_without_gateway_call(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(
        env, emails(1), START, subject="Hello {{nickname}}"
    )
    try:
        report = tick(env.deps)
        row = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert report.failed == 1
    assert row.status is RecipientStatus.FAILED
    assert row.last_error_code == "unknown_placeholder"
    assert env.gateway.messages == []


def test_transactional_send_bypasses_cap_and_pause(tmp_path: Path) -> None:
    env = make_sending_env(
        tmp_path, SendingEnvOptions(config=scheduler_config(daily_cap=1), tick_limit=5)
    )
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        tick(env.deps)
        env.app_state.set_paused(True)
        result = send_transactional(env.deps, transactional_message())
        row = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert isinstance(result, Ok)
    assert row.status is RecipientStatus.SENT
    assert len(env.gateway.sent_messages) == len(env.gateway.messages)


def test_ramp_cap_limits_first_sending_day(tmp_path: Path) -> None:
    first_day_cap = 2
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(
            config=scheduler_config(
                daily_cap=10, ramp_enabled=True, ramp_caps=(first_day_cap, 10)
            ),
            tick_limit=10,
        ),
    )
    campaign_id = add_scheduled_campaign(env, emails(4), START)
    try:
        report = tick(env.deps)
        state = env.app_state.get()
        rows = campaign_recipients(env, campaign_id)
    finally:
        env.database.close()

    assert report.sent == first_day_cap
    assert state.first_send_day == START.date()
    sent_count = sum(row.status is RecipientStatus.SENT for row in rows)
    assert sent_count == first_day_cap
