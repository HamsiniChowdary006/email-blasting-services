from datetime import date, datetime, timedelta
from typing import Sequence

from mailer.application.campaigns_types import (
    CAMPAIGN_SCAN_LIMIT,
    LOAD_HORIZON_DAYS,
    CampaignDeps,
    DayPlan,
)
from mailer.application.sending_schedule import local_day_bounds
from mailer.domain.records import Campaign, CampaignStatus, Recipient
from mailer.domain.schedule_types import Plan, PlanRequest, SchedulerConfig
from mailer.domain.scheduler import plan_sends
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
