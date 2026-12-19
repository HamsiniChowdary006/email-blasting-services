from mailer.application.sending_types import (
    ACTIVE_STATUSES,
    CAMPAIGN_SCAN_LIMIT,
    SendingDeps,
)
from mailer.domain.records import Campaign, CampaignStatus


def complete_campaigns(deps: SendingDeps) -> None:
    for campaign in deps.stores.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT):
        if campaign.status is CampaignStatus.SCHEDULED and campaign_is_finished(
            deps, campaign
        ):
            deps.stores.campaigns.set_status(campaign.id, CampaignStatus.COMPLETED)


def campaign_is_finished(deps: SendingDeps, campaign: Campaign) -> bool:
    counts = deps.stores.recipients.count_by_status(campaign.id)
    active = sum(counts.get(status, 0) for status in ACTIVE_STATUSES)
    return active == 0 and sum(counts.values()) > 0
