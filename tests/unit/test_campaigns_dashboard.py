from datetime import timedelta

import pytest
from tests.fakes.campaigns import CampaignEnv, make_campaign_env

from mailer.application.campaigns import (
    cancel_campaign,
    dashboard,
    pause_sending,
    resolve_needs_review,
    resume_sending,
    schedule_campaign,
    skipped_export,
    suppression_export,
    suppression_page,
    upload_list,
)
from mailer.application.campaigns_types import CampaignFailureKind
from mailer.application.sending import startup_recovery, tick
from mailer.domain.errors import Err, ErrorClass, Ok, SendError
from mailer.domain.records import CampaignStatus, Recipient, SuppressionReason
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, RecipientId, email_address
from mailer.infra.mail.fake_gateway import FakeGatewayCrash

PERMANENT = SendError(ErrorClass.PERMANENT, "MessageRejected", "Bad address")
RECIPIENT_COUNT = 3
SENT_COUNT = 2
FULL_PERCENT = 100
MATCH_COUNT = 2
SUPPRESSION_COUNT = 3
PAGE_SIZE = 2


def scheduled_campaign(env: CampaignEnv) -> CampaignId:
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    result = schedule_campaign(env.deps, upload.value.campaign.id)
    assert isinstance(result, Ok)
    return upload.value.campaign.id


def earliest_send(env: CampaignEnv, campaign_id: CampaignId) -> Recipient:
    rows = env.recipients.list_for_campaign(campaign_id)
    scheduled = [row for row in rows if row.send_at is not None]
    return min(
        scheduled,
        key=lambda row: (row.send_at or env.clock.now(), int(row.id)),
    )


def drive_to_needs_review(env: CampaignEnv, campaign_id: CampaignId) -> Recipient:
    first = earliest_send(env, campaign_id)
    assert first.send_at is not None
    env.clock.value = first.send_at
    env.gateway.crash_after_delivery_next()
    with pytest.raises(FakeGatewayCrash):
        tick(env.sending)
    startup_recovery(env.sending)
    rows = env.recipients.list_for_campaign(campaign_id)
    review_rows = [row for row in rows if row.status is RecipientStatus.NEEDS_REVIEW]
    assert len(review_rows) == 1
    return review_rows[0]


def test_cancel_draft_cancels_pending_recipients() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id

    result = cancel_campaign(env.deps, campaign_id)

    assert isinstance(result, Ok)
    assert result.value.status is CampaignStatus.CANCELLED
    rows = env.recipients.list_for_campaign(campaign_id)
    assert all(row.status is RecipientStatus.CANCELLED for row in rows)


def test_cancel_scheduled_keeps_sent_recipients() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    first = earliest_send(env, campaign_id)
    assert first.send_at is not None
    env.clock.value = first.send_at
    tick(env.sending)

    result = cancel_campaign(env.deps, campaign_id)

    assert isinstance(result, Ok)
    rows = env.recipients.list_for_campaign(campaign_id)
    sent = [row for row in rows if row.status is RecipientStatus.SENT]
    cancelled = [row for row in rows if row.status is RecipientStatus.CANCELLED]
    assert len(sent) == 1
    assert len(cancelled) == len(rows) - 1


def test_cancel_failures_are_typed() -> None:
    env = make_campaign_env()
    missing = cancel_campaign(env.deps, CampaignId(999))
    assert isinstance(missing, Err)
    assert missing.error.kind is CampaignFailureKind.NOT_FOUND

    campaign_id = scheduled_campaign(env)
    cancel_campaign(env.deps, campaign_id)
    again = cancel_campaign(env.deps, campaign_id)
    assert isinstance(again, Err)
    assert again.error.kind is CampaignFailureKind.NOT_CANCELLABLE


def test_pause_and_resume_replan_without_a_burst() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    env.clock.value += timedelta(minutes=10)

    pause_sending(env.deps)
    assert env.app_state.get().paused is True
    paused_report = tick(env.sending)
    assert paused_report.idle_reason == "paused"

    replanned = resume_sending(env.deps)

    assert env.app_state.get().paused is False
    assert replanned == RECIPIENT_COUNT
    rows = env.recipients.list_for_campaign(campaign_id)
    times = sorted(row.send_at for row in rows if row.send_at is not None)
    assert all(moment >= env.clock.now() + timedelta(seconds=120) for moment in times)
    assert all(
        later - earlier >= timedelta(seconds=20)
        for earlier, later in zip(times, times[1:], strict=False)
    )
    immediate = tick(env.sending)
    assert immediate.sent == 0
    actions = [entry.action for entry in env.audit.entries]
    assert "sending_paused" in actions
    assert "sending_resumed" in actions


def test_resume_clears_the_guard_pause() -> None:
    env = make_campaign_env()
    env.app_state.set_paused_by_guard(True)

    resume_sending(env.deps)

    assert env.app_state.get().paused_by_guard is False


def test_dashboard_without_a_campaign_is_empty() -> None:
    env = make_campaign_env()

    data = dashboard(env.deps)

    assert data.campaign is None
    assert data.draft is None
    assert data.today_planned == 0
    assert data.today_claimed == 0
    assert data.next_send_at is None
    assert data.needs_review == ()
    assert data.failed == ()
    assert data.recent == ()
    assert data.paused is False


def test_dashboard_reports_schedule_counts_and_next_send() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)

    data = dashboard(env.deps)

    assert data.campaign is not None
    assert data.campaign.id == campaign_id
    assert data.counts[RecipientStatus.SCHEDULED] == RECIPIENT_COUNT
    assert data.today_planned == RECIPIENT_COUNT
    assert data.today_claimed == 0
    assert data.today_progress_percent == 0
    rows = env.recipients.list_for_campaign(campaign_id)
    expected_next = min(row.send_at for row in rows if row.send_at is not None)
    assert data.next_send_at == expected_next
    assert len(data.today_times) == RECIPIENT_COUNT


def test_dashboard_reports_sent_failed_and_recent_activity() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    blocked = email_address("jane@example.com")
    assert isinstance(blocked, Ok)
    env.gateway.fail_for(blocked.value, PERMANENT)
    for _ in range(10):
        rows = env.recipients.list_for_campaign(campaign_id)
        pending = [
            row
            for row in rows
            if row.status is RecipientStatus.SCHEDULED and row.send_at is not None
        ]
        if not pending:
            break
        env.clock.value = earliest_send(env, campaign_id).send_at or env.clock.value
        tick(env.sending)

    data = dashboard(env.deps)

    assert data.today_claimed == SENT_COUNT
    assert data.today_planned == SENT_COUNT
    assert data.today_progress_percent == FULL_PERCENT
    assert len(data.failed) == 1
    assert data.failed[0].last_error_code == "MessageRejected"
    assert len(data.recent) == RECIPIENT_COUNT
    activity = [row.sent_at or row.claimed_at for row in data.recent]
    assert all(moment is not None for moment in activity)
    assert activity == sorted(activity, reverse=True)  # type: ignore[type-var]


def test_dashboard_banners_reflect_pause_kinds() -> None:
    env = make_campaign_env()
    scheduled_campaign(env)
    env.app_state.set_paused(True)
    env.audit.append(
        env.clock.now(),
        "worker",
        "sending_paused_configuration",
        {"code": "AccessDenied"},
    )

    data = dashboard(env.deps)

    assert data.paused is True
    assert data.configuration_paused is True

    pause_sending(env.deps)
    manual = dashboard(env.deps)
    assert manual.configuration_paused is False


def test_dashboard_lists_needs_review_recipients() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    parked = drive_to_needs_review(env, campaign_id)

    data = dashboard(env.deps)

    assert [row.id for row in data.needs_review] == [parked.id]


def test_resolve_needs_review_as_sent() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    parked = drive_to_needs_review(env, campaign_id)

    result = resolve_needs_review(env.deps, parked.id, was_sent=True)

    assert isinstance(result, Ok)
    assert result.value.status is RecipientStatus.SENT
    assert result.value.sent_at == env.clock.now()
    actions = [entry.action for entry in env.audit.entries]
    assert "needs_review_resolved" in actions


def test_resolve_needs_review_as_send_again_reschedules() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    parked = drive_to_needs_review(env, campaign_id)

    result = resolve_needs_review(env.deps, parked.id, was_sent=False)

    assert isinstance(result, Ok)
    assert result.value.status is RecipientStatus.SCHEDULED
    assert result.value.send_at is not None
    assert result.value.send_at > env.clock.now()


def test_resolve_needs_review_failures_are_typed() -> None:
    env = make_campaign_env()
    missing = resolve_needs_review(env.deps, RecipientId(999), was_sent=True)
    assert isinstance(missing, Err)
    assert missing.error.kind is CampaignFailureKind.NOT_FOUND

    campaign_id = scheduled_campaign(env)
    rows = env.recipients.list_for_campaign(campaign_id)
    wrong_state = resolve_needs_review(env.deps, rows[0].id, was_sent=True)
    assert isinstance(wrong_state, Err)
    assert wrong_state.error.kind is CampaignFailureKind.NOT_NEEDS_REVIEW


def test_resolve_send_again_on_a_cancelled_campaign_fails() -> None:
    env = make_campaign_env()
    campaign_id = scheduled_campaign(env)
    parked = drive_to_needs_review(env, campaign_id)
    cancel_campaign(env.deps, campaign_id)

    result = resolve_needs_review(env.deps, parked.id, was_sent=False)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.CAMPAIGN_CANCELLED
    sent_result = resolve_needs_review(env.deps, parked.id, was_sent=True)
    assert isinstance(sent_result, Ok)


def test_suppression_page_searches_and_counts_matches() -> None:
    env = make_campaign_env()
    for raw in ("jane@example.com", "bob@example.org", "jane@sample.net"):
        parsed = email_address(raw)
        assert isinstance(parsed, Ok)
        env.suppressions.add(
            parsed.value, SuppressionReason.UNSUBSCRIBED, env.clock.now(), None
        )

    rows, total = suppression_page(env.deps, "jane", 50, 0)
    page, page_total = suppression_page(env.deps, "", 2, 0)

    assert total == MATCH_COUNT
    assert [row.email.value for row in rows] == [
        "jane@example.com",
        "jane@sample.net",
    ]
    assert page_total == SUPPRESSION_COUNT
    assert len(page) == PAGE_SIZE


def test_suppression_export_contains_every_row() -> None:
    env = make_campaign_env()
    for raw in ("jane@example.com", "=x@example.com"):
        parsed = email_address(raw)
        assert isinstance(parsed, Ok)
        env.suppressions.add(
            parsed.value, SuppressionReason.MANUAL, env.clock.now(), None
        )

    text = suppression_export(env.deps)

    assert text.startswith("email,reason,date\n")
    assert "jane@example.com,manual,2026-03-02" in text
    assert "'=x@example.com,manual,2026-03-02" in text


def test_skipped_export_contains_the_stored_skips() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)

    text = skipped_export(env.deps, upload.value.campaign.id)

    assert text == "row,email,reason,detail\n"
