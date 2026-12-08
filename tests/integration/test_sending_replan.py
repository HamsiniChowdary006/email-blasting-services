from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.fakes.sending import (
    START,
    SendingEnvOptions,
    add_scheduled_campaign,
    campaign_recipients,
    emails,
    make_sending_env,
    scheduler_config,
)

from mailer.application.sending import replan_overdue, tick
from mailer.domain.records import Recipient
from mailer.domain.states import RecipientStatus

NOON = datetime(2026, 3, 2, 12, tzinfo=UTC)
DAY_END = datetime(2026, 3, 3, tzinfo=UTC)
START_BUFFER = timedelta(seconds=120)


def test_overdue_sends_are_replanned_without_a_burst(tmp_path: Path) -> None:
    hourly_cap = 10
    min_gap = timedelta(seconds=20)
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(
            config=scheduler_config(max_per_hour=hourly_cap),
            tick_limit=5,
            start=NOON,
        ),
    )
    campaign_id = add_scheduled_campaign(env, emails(20), START)
    try:
        report = tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
        send_times = scheduled_times(rows)
    finally:
        env.database.close()

    assert report.replanned == len(rows)
    assert report.sent == 0
    assert all(moment >= NOON + START_BUFFER for moment in send_times)
    assert all(moment < DAY_END for moment in send_times)
    assert all(
        later - earlier >= min_gap
        for earlier, later in zip(send_times, send_times[1:], strict=False)
    )
    assert all(
        sum(start <= moment < start + timedelta(hours=1) for moment in send_times)
        <= hourly_cap
        for start in send_times
    )


def test_sends_within_grace_are_not_replanned(tmp_path: Path) -> None:
    env = make_sending_env(
        tmp_path, SendingEnvOptions(tick_limit=5, start=START + timedelta(minutes=10))
    )
    campaign_id = add_scheduled_campaign(env, emails(2), START)
    try:
        replanned = replan_overdue(env.deps)
        report = tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
    finally:
        env.database.close()

    assert replanned == 0
    assert report.sent == len(rows)


def test_forced_replan_moves_sends_within_grace(tmp_path: Path) -> None:
    env = make_sending_env(
        tmp_path, SendingEnvOptions(tick_limit=5, start=START + timedelta(minutes=10))
    )
    campaign_id = add_scheduled_campaign(env, emails(4), START)
    try:
        unforced = replan_overdue(env.deps)
        forced = replan_overdue(env.deps, force=True)
        rows = campaign_recipients(env, campaign_id)
        send_times = scheduled_times(rows)
    finally:
        env.database.close()

    assert unforced == 0
    assert forced == len(rows)
    assert all(
        moment >= START + timedelta(minutes=10) + START_BUFFER for moment in send_times
    )
    assert len(set(send_times)) == len(send_times)


def test_forced_replan_without_candidates_moves_nothing(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    try:
        forced = replan_overdue(env.deps, force=True)
    finally:
        env.database.close()

    assert forced == 0


def test_resume_after_pause_replans_instead_of_bursting(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5))
    campaign_id = add_scheduled_campaign(env, emails(6), START)
    try:
        env.app_state.set_paused(True)
        paused_report = tick(env.deps)
        env.clock.value = NOON
        paused_report = tick(env.deps)
        env.app_state.set_paused(False)
        resumed = tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
        send_times = scheduled_times(rows)
    finally:
        env.database.close()

    assert paused_report.idle_reason == "paused"
    assert resumed.replanned == len(rows)
    assert resumed.sent == 0
    assert all(moment >= NOON + START_BUFFER for moment in send_times)
    assert env.gateway.messages == []


def test_replan_rolls_overflow_to_next_sending_day(tmp_path: Path) -> None:
    day_cap = 3
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(
            config=scheduler_config(daily_cap=day_cap),
            tick_limit=5,
            start=NOON,
        ),
    )
    campaign_id = add_scheduled_campaign(env, emails(5), START)
    try:
        replanned = replan_overdue(env.deps)
        rows = campaign_recipients(env, campaign_id)
        send_times = scheduled_times(rows)
    finally:
        env.database.close()

    today = tuple(moment for moment in send_times if moment < DAY_END)
    tomorrow = tuple(moment for moment in send_times if moment >= DAY_END)
    assert replanned == len(rows)
    assert len(today) == day_cap
    assert len(tomorrow) == len(rows) - day_cap
    assert all(moment >= NOON + START_BUFFER for moment in send_times)


def test_replan_counts_todays_claims_against_todays_capacity(
    tmp_path: Path,
) -> None:
    day_cap = 4
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(config=scheduler_config(daily_cap=day_cap), tick_limit=2),
    )
    campaign_id = add_scheduled_campaign(env, emails(6), START)
    try:
        first = tick(env.deps)
        env.clock.value = NOON
        replanned = replan_overdue(env.deps)
        rows = campaign_recipients(env, campaign_id)
        scheduled = tuple(
            row for row in rows if row.status is RecipientStatus.SCHEDULED
        )
        send_times = scheduled_times(scheduled)
    finally:
        env.database.close()

    today = tuple(moment for moment in send_times if moment < DAY_END)
    assert first.sent == len(rows) - len(scheduled)
    assert replanned == len(scheduled)
    assert len(today) == day_cap - first.sent
    assert all(moment >= NOON + START_BUFFER for moment in send_times)


def test_replanned_recipients_are_eventually_sent(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=5, start=NOON))
    campaign_id = add_scheduled_campaign(env, emails(4), START)
    try:
        tick(env.deps)
        for _ in range(200):
            rows = campaign_recipients(env, campaign_id)
            if all(row.status is RecipientStatus.SENT for row in rows):
                break
            env.clock.value += timedelta(minutes=5)
            tick(env.deps)
        rows = campaign_recipients(env, campaign_id)
    finally:
        env.database.close()

    assert all(row.status is RecipientStatus.SENT for row in rows)
    assert len(env.gateway.sent_messages) == len(rows)


def scheduled_times(rows: tuple[Recipient, ...]) -> tuple[datetime, ...]:
    return tuple(sorted(row.send_at for row in rows if row.send_at is not None))
