from datetime import timedelta
from pathlib import Path

from tests.fakes.sending import (
    SendingEnv,
    add_scheduled_campaign,
    campaign_recipients,
    emails,
    make_sending_env,
)

from mailer.application.sending import tick
from mailer.domain.states import RecipientStatus
from mailer.infra.db.repository_support import utc_timestamp

TWO = 2


def seed_outcomes(env: SendingEnv, sent: int, bounced: int, complained: int) -> None:
    total = sent + bounced + complained
    campaign_id = add_scheduled_campaign(
        env, emails(total, "past"), env.clock.now() - timedelta(days=1)
    )
    rows = campaign_recipients(env, campaign_id)
    claimed_at = utc_timestamp(env.clock.now() - timedelta(days=1))
    statuses = (
        [RecipientStatus.SENT] * sent
        + [RecipientStatus.BOUNCED] * bounced
        + [RecipientStatus.COMPLAINED] * complained
    )
    for row, status in zip(rows, statuses, strict=True):
        env.database.connection.execute(
            "UPDATE recipients SET status = ?, claimed_at = ? WHERE id = ?",
            (status.value, claimed_at, int(row.id)),
        )
    env.database.connection.commit()


def test_bounce_rate_above_threshold_auto_pauses_and_audits(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path)
    seed_outcomes(env, sent=94, bounced=6, complained=0)
    campaign_id = add_scheduled_campaign(env, emails(3), env.clock.now())

    report = tick(env.deps)

    assert report.idle_reason == "paused_by_guard"
    assert report.sent == 0
    assert env.gateway.messages == []
    assert env.app_state.get().paused_by_guard is True
    rows = campaign_recipients(env, campaign_id)
    assert {row.status for row in rows} == {RecipientStatus.SCHEDULED}
    entries = [
        entry
        for entry in env.audit.recent(10)
        if entry.action == "sending_auto_paused_guard"
    ]
    assert len(entries) == 1
    assert entries[0].detail["reason"] == "bounce_rate"
    assert entries[0].detail["bounced"] == "6"
    env.database.close()


def test_complaint_after_min_sample_auto_pauses(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path)
    seed_outcomes(env, sent=49, bounced=0, complained=1)
    add_scheduled_campaign(env, emails(1), env.clock.now())

    report = tick(env.deps)

    assert report.idle_reason == "paused_by_guard"
    assert report.sent == 0
    assert env.app_state.get().paused_by_guard is True
    env.database.close()


def test_bad_rate_below_min_sample_does_not_pause(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path)
    seed_outcomes(env, sent=10, bounced=5, complained=0)
    add_scheduled_campaign(env, emails(2), env.clock.now())

    report = tick(env.deps)

    assert report.sent == TWO
    assert env.app_state.get().paused_by_guard is False
    env.database.close()


def test_explicit_resume_restarts_guard_window(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path)
    seed_outcomes(env, sent=94, bounced=6, complained=0)
    add_scheduled_campaign(env, emails(2), env.clock.now())
    assert tick(env.deps).idle_reason == "paused_by_guard"

    env.clock.value += timedelta(minutes=30)
    env.app_state.set_paused_by_guard(False)
    env.audit.append(env.clock.now(), "client", "sending_resumed", {})
    report = tick(env.deps)

    assert report.sent == TWO
    assert env.app_state.get().paused_by_guard is False
    env.database.close()
