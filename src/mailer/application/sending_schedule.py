from datetime import UTC, date, datetime, time, timedelta
from typing import Sequence

from mailer.application.sending_types import (
    CAMPAIGN_SCAN_LIMIT,
    RETRY_JITTER_SECONDS,
    WINDOW_SEARCH_DAYS,
    SendingDeps,
)
from mailer.domain.errors import ProgrammerError
from mailer.domain.ports import Rng
from mailer.domain.records import CampaignStatus, Recipient
from mailer.domain.schedule_types import PlanRequest, SchedulerConfig
from mailer.domain.scheduler import local_window_time, plan_sends
from mailer.domain.states import RecipientStatus
from mailer.domain.user_config import scheduler_config_with_cap
from mailer.domain.values import RecipientId


def replan_overdue(deps: SendingDeps, force: bool = False) -> int:
    now = deps.runtime.clock.now()
    user_config = deps.user_config.current()
    if user_config is None:
        return 0
    config = scheduler_config_with_cap(deps.pacing.scheduler_config, user_config)
    today = now.astimezone(config.timezone).date()
    day_start, day_end = local_day_bounds(config, today)
    scheduled = scheduled_recipients(deps)
    candidates = tuple(row for row in scheduled if required_send_at(row) < day_end)
    if not candidates:
        return 0
    threshold = now - timedelta(minutes=deps.pacing.lateness_grace_minutes)
    if not force and not any(required_send_at(row) < threshold for row in candidates):
        return 0
    load = existing_load(deps, scheduled, today, day_start, day_end)
    state = deps.runtime.app_state.get()
    plan = plan_sends(
        PlanRequest(
            tuple(row.id for row in candidates), load, state.first_send_day, now
        ),
        config,
        deps.runtime.rng,
    )
    assignments = tuple(
        (send.recipient_id, send.send_at) for send in plan.sends
    ) + unplaced_assignments(plan.unplaced, config, today)
    with deps.stores.transactions.transaction():
        deps.stores.recipients.reschedule(assignments)
        deps.stores.audit.append(
            now,
            "worker",
            "sending_replanned_overdue",
            {"count": str(len(assignments))},
        )
    return len(assignments)


def retry_send_at(deps: SendingDeps, now: datetime, attempt_count: int) -> datetime:
    backoffs = deps.pacing.retry_backoff_minutes
    if not backoffs:
        raise ProgrammerError("Retry backoff settings must not be empty.")
    minutes = backoffs[min(attempt_count, len(backoffs) - 1)]
    jitter = deps.runtime.rng.randint(0, RETRY_JITTER_SECONDS)
    candidate = now + timedelta(minutes=minutes, seconds=jitter)
    return clamp_into_window(candidate, deps.pacing.scheduler_config, deps.runtime.rng)


def clamp_into_window(moment: datetime, config: SchedulerConfig, rng: Rng) -> datetime:
    first_day = moment.astimezone(config.timezone).date()
    for offset in range(WINDOW_SEARCH_DAYS):
        day = first_day + timedelta(days=offset)
        if day.weekday() not in config.sending_days:
            continue
        start = local_window_time(day, config.window_start, config)
        end = local_window_time(day, config.window_end, config)
        if offset == 0 and start <= moment < end:
            return moment
        if offset == 0 and moment >= end:
            continue
        jittered = start + timedelta(seconds=rng.randint(0, RETRY_JITTER_SECONDS))
        return jittered if jittered < end else start
    raise ProgrammerError("No sending window found for a retry.")


def scheduled_recipients(deps: SendingDeps) -> tuple[Recipient, ...]:
    rows: list[Recipient] = []
    for campaign in deps.stores.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT):
        if campaign.status is not CampaignStatus.SCHEDULED:
            continue
        rows.extend(
            row
            for row in deps.stores.recipients.list_for_campaign(campaign.id)
            if row.status is RecipientStatus.SCHEDULED and row.send_at is not None
        )
    return tuple(rows)


def existing_load(
    deps: SendingDeps,
    scheduled: Sequence[Recipient],
    today: date,
    day_start: datetime,
    day_end: datetime,
) -> dict[date, int]:
    load: dict[date, int] = {
        today: deps.stores.recipients.count_claimed_between(day_start, day_end)
    }
    config = deps.pacing.scheduler_config
    for row in scheduled:
        send_at = required_send_at(row)
        if send_at >= day_end:
            day = send_at.astimezone(config.timezone).date()
            load[day] = load.get(day, 0) + 1
    return load


def unplaced_assignments(
    unplaced: Sequence[RecipientId], config: SchedulerConfig, today: date
) -> tuple[tuple[RecipientId, datetime], ...]:
    assignments: list[tuple[RecipientId, datetime]] = []
    day = next_sending_day(today, config)
    slot = local_window_time(day, config.window_start, config)
    for recipient_id in unplaced:
        if slot >= local_window_time(day, config.window_end, config):
            day = next_sending_day(day, config)
            slot = local_window_time(day, config.window_start, config)
        assignments.append((recipient_id, slot))
        slot += timedelta(seconds=max(config.min_gap_seconds, 1))
    return tuple(assignments)


def next_sending_day(day: date, config: SchedulerConfig) -> date:
    for offset in range(1, WINDOW_SEARCH_DAYS + 1):
        candidate = day + timedelta(days=offset)
        if candidate.weekday() in config.sending_days:
            return candidate
    raise ProgrammerError("No sending day found for re-planning.")


def local_day_bounds(config: SchedulerConfig, day: date) -> tuple[datetime, datetime]:
    start = local_window_time(day, time.min, config)
    end = local_window_time(day + timedelta(days=1), time.min, config)
    return start.astimezone(UTC), end.astimezone(UTC)


def required_send_at(recipient: Recipient) -> datetime:
    if recipient.send_at is None:
        raise ProgrammerError("Scheduled recipient is missing a send time.")
    return recipient.send_at
