import hashlib
from datetime import datetime
from typing import Sequence

from mailer.application.campaigns_plan import latest_campaign, plan_for
from mailer.application.campaigns_types import (
    CAMPAIGN_SCAN_LIMIT,
    SUPPRESSION_PAGE_CHUNK,
    CampaignDeps,
    CampaignFailure,
    CampaignFailureKind,
    DashboardData,
    UploadOutcome,
)
from mailer.application.sending_schedule import local_day_bounds
from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.import_types import ImportReport
from mailer.domain.records import (
    AppState,
    Campaign,
    CampaignExportRow,
    CampaignStatus,
    LicenseStatus,
    NewRecipient,
    Recipient,
    Suppression,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, RecipientId

PAUSE_ACTIONS = ("sending_paused_configuration", "sending_paused", "sending_resumed")


def current_draft(deps: CampaignDeps) -> Campaign | None:
    return latest_campaign(deps, (CampaignStatus.DRAFT,))


def dashboard(deps: CampaignDeps) -> DashboardData:
    now = deps.clock.now()
    state = deps.app_state.get()
    current = current_campaign(deps)
    current_rows = campaign_rows(deps, current)
    today = today_data(deps, current_rows, now)
    scanned = scanned_recipients(deps)
    return DashboardData(
        campaign=current,
        draft=current_draft(deps),
        counts=deps.recipients.count_by_status(current.id) if current else {},
        today_planned=today[0],
        today_claimed=today[1],
        today_progress_percent=progress_percent(today[1], today[0]),
        next_send_at=next_send_at(current_rows),
        today_times=today[2],
        needs_review=tuple(
            row for row in scanned if row.status is RecipientStatus.NEEDS_REVIEW
        ),
        failed=tuple(
            row for row in current_rows if row.status is RecipientStatus.FAILED
        ),
        recent=recent_activity(scanned),
        paused=state.paused,
        paused_by_guard=state.paused_by_guard,
        license_suspended=state.license_status is LicenseStatus.SUSPENDED,
        configuration_paused=configuration_paused(deps, state),
    )


def current_campaign(deps: CampaignDeps) -> Campaign | None:
    scheduled = latest_campaign(deps, (CampaignStatus.SCHEDULED,))
    if scheduled is not None:
        return scheduled
    paused = latest_campaign(deps, (CampaignStatus.PAUSED,))
    if paused is not None:
        return paused
    return latest_campaign(deps, (CampaignStatus.COMPLETED, CampaignStatus.CANCELLED))


def campaign_rows(
    deps: CampaignDeps, campaign: Campaign | None
) -> tuple[Recipient, ...]:
    if campaign is None:
        return ()
    return deps.recipients.list_for_campaign(campaign.id)


def scanned_recipients(deps: CampaignDeps) -> tuple[Recipient, ...]:
    rows: list[Recipient] = []
    for campaign in deps.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT):
        rows.extend(deps.recipients.list_for_campaign(campaign.id))
    return tuple(rows)


def today_data(
    deps: CampaignDeps, current_rows: Sequence[Recipient], now: datetime
) -> tuple[int, int, tuple[datetime, ...]]:
    today = now.astimezone(deps.scheduler_config.timezone).date()
    day_start, day_end = local_day_bounds(deps.scheduler_config, today)
    claimed = deps.recipients.count_claimed_between(day_start, day_end)
    times = tuple(
        sorted(
            row.send_at
            for row in current_rows
            if row.status is RecipientStatus.SCHEDULED
            and row.send_at is not None
            and day_start <= row.send_at < day_end
        )
    )
    return len(times) + claimed, claimed, times


def progress_percent(claimed: int, planned: int) -> int:
    if planned <= 0:
        return 0
    return min(100, (claimed * 100) // planned)


def next_send_at(rows: Sequence[Recipient]) -> datetime | None:
    times = [
        row.send_at
        for row in rows
        if row.status is RecipientStatus.SCHEDULED and row.send_at is not None
    ]
    return min(times) if times else None


def recent_activity(rows: Sequence[Recipient]) -> tuple[Recipient, ...]:
    active = [
        row for row in rows if row.sent_at is not None or row.claimed_at is not None
    ]
    ordered = sorted(
        active,
        key=lambda row: (activity_at(row), int(row.id)),
        reverse=True,
    )
    return tuple(ordered[:10])


def activity_at(row: Recipient) -> datetime:
    moment = row.sent_at if row.sent_at is not None else row.claimed_at
    if moment is None:
        raise ProgrammerError("Recent activity requires a send or claim time.")
    return moment


def configuration_paused(deps: CampaignDeps, state: AppState) -> bool:
    if not state.paused:
        return False
    for entry in deps.audit.recent(50):
        if entry.action in PAUSE_ACTIONS:
            return entry.action == "sending_paused_configuration"
    return False


def resolve_needs_review(
    deps: CampaignDeps, recipient_id: RecipientId, was_sent: bool
) -> Result[Recipient, CampaignFailure]:
    recipient = deps.recipients.get(recipient_id)
    if recipient is None:
        return Err(CampaignFailure(CampaignFailureKind.NOT_FOUND))
    if recipient.status is not RecipientStatus.NEEDS_REVIEW:
        return Err(CampaignFailure(CampaignFailureKind.NOT_NEEDS_REVIEW))
    if was_sent:
        return resolve_as_sent(deps, recipient)
    return resolve_as_again(deps, recipient)


def resolve_as_sent(
    deps: CampaignDeps, recipient: Recipient
) -> Result[Recipient, CampaignFailure]:
    now = deps.clock.now()
    with deps.transactions.transaction():
        moved = deps.recipients.resolve_needs_review(
            recipient.id, RecipientStatus.SENT, now
        )
        if not moved:
            return Err(CampaignFailure(CampaignFailureKind.NOT_NEEDS_REVIEW))
        deps.audit.append(
            now,
            "client",
            "needs_review_resolved",
            {"recipient_id": str(int(recipient.id)), "resolution": "sent"},
        )
    return Ok(required_recipient(deps, recipient.id))


def resolve_as_again(
    deps: CampaignDeps, recipient: Recipient
) -> Result[Recipient, CampaignFailure]:
    campaign = deps.campaigns.get(recipient.campaign_id)
    if campaign is not None and campaign.status is CampaignStatus.CANCELLED:
        return Err(CampaignFailure(CampaignFailureKind.CAMPAIGN_CANCELLED))
    now = deps.clock.now()
    plan = plan_for(deps, (recipient.id,), now)
    if plan.unplaced or not plan.sends:
        return Err(CampaignFailure(CampaignFailureKind.UNPLACED, count=1))
    send_at = plan.sends[0].send_at
    with deps.transactions.transaction():
        moved = deps.recipients.resolve_needs_review(
            recipient.id, RecipientStatus.SCHEDULED, now, send_at
        )
        if not moved:
            return Err(CampaignFailure(CampaignFailureKind.NOT_NEEDS_REVIEW))
        deps.audit.append(
            now,
            "client",
            "needs_review_resolved",
            {
                "recipient_id": str(int(recipient.id)),
                "resolution": "again",
                "send_at": send_at.isoformat(),
            },
        )
    return Ok(required_recipient(deps, recipient.id))


def required_recipient(deps: CampaignDeps, recipient_id: RecipientId) -> Recipient:
    recipient = deps.recipients.get(recipient_id)
    if recipient is None:
        raise ProgrammerError("Recipient disappeared during its own transaction.")
    return recipient


def suppression_page(
    deps: CampaignDeps, query: str, limit: int, offset: int
) -> tuple[tuple[Suppression, ...], int]:
    rows = deps.suppressions.search(query, limit, offset)
    total = deps.suppressions.count() if not query else count_matching(deps, query)
    return rows, total


def count_matching(deps: CampaignDeps, query: str) -> int:
    total = 0
    offset = 0
    while True:
        chunk = deps.suppressions.search(query, SUPPRESSION_PAGE_CHUNK, offset)
        total += len(chunk)
        if len(chunk) < SUPPRESSION_PAGE_CHUNK:
            return total
        offset += SUPPRESSION_PAGE_CHUNK


def suppression_export(deps: CampaignDeps) -> str:
    rows: list[Suppression] = []
    offset = 0
    while True:
        chunk = deps.suppressions.search("", SUPPRESSION_PAGE_CHUNK, offset)
        rows.extend(chunk)
        if len(chunk) < SUPPRESSION_PAGE_CHUNK:
            break
        offset += SUPPRESSION_PAGE_CHUNK
    return deps.exporter.suppression_csv(tuple(rows))


def contacts_export(deps: CampaignDeps) -> str:
    contacts: dict[str, NewRecipient] = {}
    for campaign in reversed(deps.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT)):
        for row in deps.recipients.list_for_campaign(campaign.id):
            contacts[row.email.value] = NewRecipient(
                row.email, row.list_type, row.first_name, row.last_name, row.company
            )
    rows = tuple(contacts[key] for key in sorted(contacts))
    audit_export(deps, "contacts", len(rows))
    return deps.exporter.contacts_csv(rows)


def campaigns_export(deps: CampaignDeps) -> str:
    campaigns = tuple(reversed(deps.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT)))
    rows = tuple(
        CampaignExportRow(campaign, deps.recipients.count_by_status(campaign.id))
        for campaign in campaigns
    )
    audit_export(deps, "campaigns", len(rows))
    return deps.exporter.campaigns_csv(rows)


def audit_export(deps: CampaignDeps, kind: str, rows: int) -> None:
    deps.audit.append(
        deps.clock.now(), "client", "data_exported", {"kind": kind, "rows": str(rows)}
    )


def skipped_export(deps: CampaignDeps, campaign_id: CampaignId) -> str:
    return deps.exporter.skipped_csv(deps.skips.list_for_campaign(campaign_id))


def campaign_counts(
    deps: CampaignDeps, campaign_id: CampaignId
) -> dict[RecipientStatus, int]:
    return dict(deps.recipients.count_by_status(campaign_id))


def upload_outcome_for(deps: CampaignDeps, campaign: Campaign) -> UploadOutcome:
    rows = deps.recipients.list_for_campaign(campaign.id)
    kept = tuple(
        NewRecipient(
            row.email, row.list_type, row.first_name, row.last_name, row.company
        )
        for row in rows
        if row.status is not RecipientStatus.CANCELLED
    )
    skipped = deps.skips.list_for_campaign(campaign.id)
    report = ImportReport(kept, skipped, len(kept) + len(skipped))
    return UploadOutcome(campaign, report)


def upload_audit_detail(filename: str, data: bytes, reason: str) -> dict[str, str]:
    detail = {
        "filename": filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1][:120],
        "bytes": str(len(data)),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    if reason:
        detail["reason"] = reason
    return detail


def audit_rejected_upload(
    deps: CampaignDeps, filename: str, data: bytes, reason: str
) -> None:
    deps.audit.append(
        deps.clock.now(),
        "client",
        "list_upload_rejected",
        upload_audit_detail(filename, data, reason),
    )
