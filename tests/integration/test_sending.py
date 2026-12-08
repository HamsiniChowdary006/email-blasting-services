from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.fakes.rng import LowRng
from tests.fakes.sending import (
    START,
    SendingEnvOptions,
    add_scheduled_campaign,
    campaign_recipients,
    drive_until_sent,
    emails,
    make_sending_env,
    scheduler_config,
)

from mailer.application.sending import tick
from mailer.domain.errors import ErrorClass, SendError
from mailer.domain.records import (
    CampaignStatus,
    Recipient,
    SuppressionReason,
)
from mailer.domain.states import RecipientStatus

TRANSIENT = SendError(ErrorClass.TRANSIENT, "Throttling", "Slow down")
PERMANENT = SendError(ErrorClass.PERMANENT, "MessageRejected", "Bad address")
CONFIGURATION = SendError(ErrorClass.CONFIGURATION, "SendingPausedException", "Paused")


def test_tick_sends_due_recipients_and_completes_campaign(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    campaign_id = add_scheduled_campaign(env, emails(3), START)
    try:
        report = tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
        campaign = env.campaigns.get(campaign_id)
    finally:
        env.database.close()

    assert report.claimed == len(rows)
    assert report.sent == len(rows)
    assert report.idle_reason is None
    assert all(row.status is RecipientStatus.SENT for row in rows)
    assert all(row.provider_message_id is not None for row in rows)
    assert campaign is not None
    assert campaign.status is CampaignStatus.COMPLETED
    assert len(env.gateway.sent_messages) == len(rows)


def test_suppressed_address_is_skipped_at_send_time(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    campaign_id = add_scheduled_campaign(env, emails(2), START)
    rows = campaign_recipients(env, campaign_id)
    try:
        env.suppressions.add(
            rows[0].email, SuppressionReason.UNSUBSCRIBED, START, campaign_id
        )
        report = tick(env.deps)
        refreshed = campaign_recipients(env, campaign_id)
        campaign = env.campaigns.get(campaign_id)
    finally:
        env.database.close()

    assert report.suppressed == 1
    assert report.sent == 1
    assert refreshed[0].status is RecipientStatus.SUPPRESSED
    assert refreshed[1].status is RecipientStatus.SENT
    assert tuple(message.to for message in env.gateway.sent_messages) == (
        refreshed[1].email,
    )
    assert campaign is not None
    assert campaign.status is CampaignStatus.COMPLETED


def test_daily_cap_is_enforced_across_ticks(tmp_path: Path) -> None:
    day_cap = 3
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(config=scheduler_config(daily_cap=day_cap), tick_limit=10),
    )
    campaign_id = add_scheduled_campaign(env, emails(5), START)
    day_one_end = START.replace(hour=0) + timedelta(days=1)
    try:
        first = tick(env.deps)
        second = tick(env.deps)
        drive_until_sent(env, campaign_id)
        rows = campaign_recipients(env, campaign_id)
        day_one_claimed = env.recipients.count_claimed_between(
            START.replace(hour=0), day_one_end
        )
        day_two_claimed = env.recipients.count_claimed_between(
            day_one_end, day_one_end + timedelta(days=1)
        )
    finally:
        env.database.close()

    assert first.sent == day_cap
    assert second.claimed == 0
    assert second.idle_reason == "daily_cap"
    assert day_one_claimed == day_cap
    assert day_two_claimed == len(rows) - day_cap
    assert all(row.status is RecipientStatus.SENT for row in rows)


def test_rolling_hour_cap_limits_claims(tmp_path: Path) -> None:
    hourly_cap = 2
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(
            config=scheduler_config(max_per_hour=hourly_cap), tick_limit=10
        ),
    )
    campaign_id = add_scheduled_campaign(env, emails(5), START)
    try:
        first = tick(env.deps)
        second = tick(env.deps)
        drive_until_sent(env, campaign_id)
        rows = campaign_recipients(env, campaign_id)
    finally:
        env.database.close()

    assert first.sent == hourly_cap
    assert second.claimed == 0
    assert second.idle_reason == "hourly_cap"
    assert all(row.status is RecipientStatus.SENT for row in rows)
    assert rolling_hour_claims_hold(rows, hourly_cap)


def rolling_hour_claims_hold(rows: tuple[Recipient, ...], hourly_cap: int) -> bool:
    claim_times = sorted(row.claimed_at for row in rows if row.claimed_at is not None)
    return all(
        sum(start <= moment < start + timedelta(hours=1) for moment in claim_times)
        <= hourly_cap
        for start in claim_times
    )


def test_transient_failures_retry_with_backoff_then_fail(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(rng=LowRng(), tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        reports = []
        for _ in range(4):
            env.gateway.fail_next(TRANSIENT)
            reports.append(tick(env.deps))
            row = campaign_recipients(env, campaign_id)[0]
            if row.send_at is not None:
                env.clock.value = row.send_at
        final = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert [report.retried for report in reports[:3]] == [1, 1, 1]
    assert reports[3].failed == 1
    assert final.status is RecipientStatus.FAILED
    assert final.attempt_count == len(reports)
    assert final.last_error_code == TRANSIENT.code
    assert env.gateway.sent_messages == ()


def test_transient_retry_times_use_configured_backoffs(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(rng=LowRng(), tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    expected_offsets = (
        timedelta(minutes=2),
        timedelta(minutes=10),
        timedelta(minutes=30),
    )
    try:
        for offset in expected_offsets:
            env.gateway.fail_next(TRANSIENT)
            tick(env.deps)
            row = campaign_recipients(env, campaign_id)[0]
            assert row.send_at == env.clock.value + offset
            env.clock.value = row.send_at
    finally:
        env.database.close()


def test_retry_after_window_end_clamps_to_next_sending_day(tmp_path: Path) -> None:
    late = datetime(2026, 3, 2, 17, 58, tzinfo=UTC)
    env = make_sending_env(
        tmp_path, SendingEnvOptions(rng=LowRng(), tick_limit=5, start=late)
    )
    campaign_id = add_scheduled_campaign(env, emails(1), late)
    try:
        env.gateway.fail_next(TRANSIENT)
        tick(env.deps)
        row = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert row.status is RecipientStatus.SCHEDULED
    assert row.send_at == datetime(2026, 3, 3, 8, tzinfo=UTC)


def test_permanent_failure_is_not_retried(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(1), START)
    try:
        env.gateway.fail_next(PERMANENT)
        report = tick(env.deps)
        env.clock.value = START + timedelta(hours=2)
        second = tick(env.deps)
        row = campaign_recipients(env, campaign_id)[0]
    finally:
        env.database.close()

    assert report.failed == 1
    assert second.claimed == 0
    assert row.status is RecipientStatus.FAILED
    assert row.attempt_count == 1
    assert len(env.gateway.messages) == 1


def test_configuration_error_pauses_sending_without_burning_retries(
    tmp_path: Path,
) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(3), START)
    try:
        env.gateway.fail_next(CONFIGURATION)
        report = tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
        state = env.app_state.get()
        second = tick(env.deps)
        audit_actions = tuple(entry.action for entry in env.audit.recent(10))
    finally:
        env.database.close()

    assert report.sent == 0
    assert report.released == len(rows) - 1
    assert all(row.status is RecipientStatus.SCHEDULED for row in rows)
    assert all(row.attempt_count == 0 for row in rows)
    assert all(row.send_at == START for row in rows)
    assert state.paused is True
    assert second.idle_reason == "paused"
    assert "sending_paused_configuration" in audit_actions
    assert len(env.gateway.messages) == 1
