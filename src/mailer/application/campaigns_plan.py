from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Sequence

from mailer.application.campaigns_types import (
    CAMPAIGN_SCAN_LIMIT,
    LOAD_HORIZON_DAYS,
    CampaignDeps,
    CampaignFailure,
    CampaignFailureKind,
    DayPlan,
)
from mailer.application.sending_schedule import local_day_bounds
from mailer.domain.errors import Err, Ok, Result
from mailer.domain.records import Campaign, CampaignStatus, Recipient
from mailer.domain.sandbox import SandboxDecision
from mailer.domain.schedule_types import Plan, PlanRequest, SchedulerConfig
from mailer.domain.scheduler import effective_cap, plan_sends
from mailer.domain.states import RecipientStatus
from mailer.domain.user_config import scheduler_config_with_cap
from mailer.domain.values import CampaignId, RecipientId


def latest_campaign(
    deps: CampaignDeps, statuses: Sequence[CampaignStatus]
) -> Campaign | None:
    matches = [
        campaign
        for campaign in deps.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT)
        if campaign.status in statuses
    ]
    if not matches:
        return None
    return max(matches, key=lambda campaign: (campaign.created_at, int(campaign.id)))


def pending_recipients(
    deps: CampaignDeps, campaign_id: CampaignId
) -> tuple[Recipient, ...]:
    rows = deps.recipients.list_for_campaign(campaign_id)
    pending = [row for row in rows if row.status is RecipientStatus.PENDING]
    return tuple(sorted(pending, key=lambda row: int(row.id)))


def effective_scheduler_config(deps: CampaignDeps) -> SchedulerConfig:
    config = deps.user_config.current()
    if config is None:
        return deps.scheduler_config
    return scheduler_config_with_cap(deps.scheduler_config, config)


def plan_for(
    deps: CampaignDeps, recipient_ids: Sequence[RecipientId], now: datetime
) -> Plan:
    state = deps.app_state.get()
    request = PlanRequest(
        tuple(recipient_ids), existing_load(deps, now), state.first_send_day, now
    )
    return plan_sends(request, effective_scheduler_config(deps), deps.rng)


def existing_load(deps: CampaignDeps, now: datetime) -> dict[date, int]:
    config = deps.scheduler_config
    today = now.astimezone(config.timezone).date()
    day_start, day_end = local_day_bounds(config, today)
    load: dict[date, int] = {
        today: deps.recipients.count_claimed_between(day_start, day_end)
    }
    horizon_end = day_end + timedelta(days=LOAD_HORIZON_DAYS)
    for moment in deps.recipients.planned_send_times(day_end, horizon_end):
        day = moment.astimezone(config.timezone).date()
        load[day] = load.get(day, 0) + 1
    return load


def day_plans(deps: CampaignDeps, plan: Plan) -> tuple[DayPlan, ...]:
    grouped: dict[date, list[datetime]] = {}
    for send in plan.sends:
        day = send.send_at.astimezone(deps.scheduler_config.timezone).date()
        grouped.setdefault(day, []).append(send.send_at)
    return tuple(
        DayPlan(day, len(times), min(times), max(times))
        for day, times in sorted(grouped.items())
    )


def immediate_capacity(deps: CampaignDeps, now: datetime) -> int:
    config = effective_scheduler_config(deps)
    today = now.astimezone(config.timezone).date()
    first_day = deps.app_state.get().first_send_day or today
    cap = effective_cap(today, first_day, config)
    return max(0, cap - existing_load(deps, now).get(today, 0))


def campaign_assignments(
    deps: CampaignDeps,
    pending: tuple[Recipient, ...],
    now: datetime,
    immediate: bool,
) -> Result[
    tuple[tuple[tuple[RecipientId, datetime], ...], Plan | None], CampaignFailure
]:
    if immediate:
        excess = len(pending) - immediate_capacity(deps, now)
        if excess > 0:
            return Err(CampaignFailure(CampaignFailureKind.UNPLACED, count=excess))
        return Ok((tuple((row.id, now) for row in pending), None))
    plan = plan_for(deps, tuple(row.id for row in pending), now)
    if plan.unplaced:
        return Err(
            CampaignFailure(CampaignFailureKind.UNPLACED, count=len(plan.unplaced))
        )
    return Ok((tuple((send.recipient_id, send.send_at) for send in plan.sends), plan))


@dataclass(frozen=True)
class SchedulePersist:
    campaign_id: CampaignId
    total: int
    assignments: tuple[tuple[RecipientId, datetime], ...]
    plan: Plan | None
    now: datetime
    immediate: bool
    sandbox: SandboxDecision


def persist_schedule(deps: CampaignDeps, request: SchedulePersist) -> None:
    with deps.transactions.transaction():
        deps.recipients.schedule(request.assignments)
        if request.immediate:
            today = request.now.astimezone(deps.scheduler_config.timezone).date()
            if deps.app_state.get().first_send_day is None:
                deps.app_state.set_first_send_day(today)
        elif request.plan is not None and request.plan.first_send_day is not None:
            deps.app_state.set_first_send_day(request.plan.first_send_day)
        deps.campaigns.set_status(request.campaign_id, CampaignStatus.SCHEDULED)
        deps.audit.append(
            request.now,
            "client",
            "campaign_scheduled",
            {
                "campaign_id": str(int(request.campaign_id)),
                "total": str(request.total),
                "days": (
                    "1"
                    if request.plan is None
                    else str(len(day_plans(deps, request.plan)))
                ),
                "timing": "immediate" if request.immediate else "scheduled",
                "mode": request.sandbox.mode.value,
            },
        )
