import difflib
from datetime import datetime

from mailer.application.campaign_screening import (
    flag_impersonation,
    queue_preflight_failure,
    screening_violations,
)
from mailer.application.campaigns_dashboard import (
    campaign_counts as campaign_counts,
)
from mailer.application.campaigns_dashboard import (
    current_draft as current_draft,
)
from mailer.application.campaigns_dashboard import (
    dashboard as dashboard,
)
from mailer.application.campaigns_dashboard import (
    resolve_needs_review as resolve_needs_review,
)
from mailer.application.campaigns_dashboard import (
    skipped_export as skipped_export,
)
from mailer.application.campaigns_dashboard import (
    suppression_export as suppression_export,
)
from mailer.application.campaigns_dashboard import (
    suppression_page as suppression_page,
)
from mailer.application.campaigns_dashboard import (
    upload_outcome_for as upload_outcome_for,
)
from mailer.application.campaigns_plan import day_plans, pending_recipients, plan_for
from mailer.application.campaigns_sandbox import campaign_sandbox_decision
from mailer.application.campaigns_types import CAMPAIGN_SCAN_LIMIT
from mailer.application.campaigns_types import (
    CampaignDeps as CampaignDeps,
)
from mailer.application.campaigns_types import (
    CampaignFailure as CampaignFailure,
)
from mailer.application.campaigns_types import (
    CampaignFailureKind as CampaignFailureKind,
)
from mailer.application.campaigns_types import (
    DashboardData as DashboardData,
)
from mailer.application.campaigns_types import (
    DayPlan as DayPlan,
)
from mailer.application.campaigns_types import (
    Review as Review,
)
from mailer.application.campaigns_types import (
    TemplateFailure as TemplateFailure,
)
from mailer.application.campaigns_types import (
    UploadOutcome as UploadOutcome,
)
from mailer.application.importing import import_recipients
from mailer.application.sending import replan_overdue
from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.import_types import ImportFailure, ImportRequest
from mailer.domain.records import (
    Campaign,
    CampaignStatus,
    NewCampaign,
    NewRecipient,
    Recipient,
    TemplateRecord,
    TransitionRequest,
)
from mailer.domain.rendering import (
    PLACEHOLDER_NAMES,
    RenderedMessage,
    RenderErrorKind,
    RenderFailure,
    RenderRequest,
    render_message,
    validate_template,
)
from mailer.domain.sandbox import SandboxDecision
from mailer.domain.states import RecipientStatus
from mailer.domain.tokens import make_unsubscribe_token, unsubscribe_url
from mailer.domain.user_config import sender_identity
from mailer.domain.values import CampaignId

DEFAULT_TEMPLATE_SUBJECT = "Following up"
DEFAULT_TEMPLATE_BODY = (
    "Hello {{first_name}},\n\n"
    "I am reaching out about your claim and would welcome a short "
    "conversation.\n\n"
    "Best regards"
)
MAX_CAMPAIGN_NAME_LENGTH = 120
CANCELLABLE_STATUSES = (
    CampaignStatus.DRAFT,
    CampaignStatus.SCHEDULED,
    CampaignStatus.PAUSED,
)


def current_template(deps: CampaignDeps) -> TemplateRecord:
    stored = deps.template.get()
    if stored is not None:
        return stored
    return TemplateRecord(
        DEFAULT_TEMPLATE_SUBJECT, DEFAULT_TEMPLATE_BODY, deps.clock.now()
    )


def save_template(
    deps: CampaignDeps, subject: str, body: str
) -> Result[TemplateRecord, TemplateFailure]:
    failure = template_failure(subject, body)
    if failure is not None:
        return Err(failure)
    violations = screening_violations(deps, subject, body)
    if violations:
        flag_impersonation(deps, violations, "template_save")
        return Err(TemplateFailure(screening=violations))
    return Ok(store_template(deps, subject.strip(), body, "template_saved"))


def reset_template(
    deps: CampaignDeps,
) -> Result[TemplateRecord, TemplateFailure]:
    record = store_template(
        deps, DEFAULT_TEMPLATE_SUBJECT, DEFAULT_TEMPLATE_BODY, "template_reset"
    )
    return Ok(record)


def template_failure(subject: str, body: str) -> TemplateFailure | None:
    result = validate_template(subject, body)
    if isinstance(result, Err):
        return failure_with_suggestion(result.error)
    if "\r" in subject or "\n" in subject:
        return TemplateFailure(RenderErrorKind.SUBJECT_HEADER_INJECTION)
    return None


def failure_with_suggestion(failure: RenderFailure) -> TemplateFailure:
    suggestion = None
    if failure.kind is RenderErrorKind.UNKNOWN_PLACEHOLDER and failure.placeholder:
        matches = difflib.get_close_matches(
            failure.placeholder, PLACEHOLDER_NAMES, n=1, cutoff=0.5
        )
        suggestion = matches[0] if matches else None
    return TemplateFailure(failure.kind, failure.placeholder, suggestion)


def store_template(
    deps: CampaignDeps, subject: str, body: str, action: str
) -> TemplateRecord:
    now = deps.clock.now()
    with deps.transactions.transaction():
        deps.template.save(subject, body, now)
        deps.audit.append(now, "client", action, {"subject": subject})
    return TemplateRecord(subject, body, now)


def upload_list(
    deps: CampaignDeps, filename: str, data: bytes
) -> Result[UploadOutcome, ImportFailure]:
    request = ImportRequest(filename, data, deps.limits)
    result = import_recipients(request, deps.readers, deps.suppressions)
    if isinstance(result, Err):
        return result
    report = result.value
    now = deps.clock.now()
    template = current_template(deps)
    with deps.transactions.transaction():
        cancel_drafts(deps, now)
        campaign_id = deps.campaigns.create(
            NewCampaign(
                campaign_name(filename),
                filename,
                template.subject,
                template.body_text,
                now,
            )
        )
        deps.recipients.add_many(campaign_id, report.kept)
        deps.skips.add_many(campaign_id, report.skipped)
        deps.audit.append(
            now,
            "client",
            "list_uploaded",
            {
                "campaign_id": str(int(campaign_id)),
                "kept": str(len(report.kept)),
                "skipped": str(len(report.skipped)),
                "total": str(report.total_rows),
            },
        )
    return Ok(UploadOutcome(required_campaign(deps, campaign_id), report))


def campaign_name(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    stem = basename.rsplit(".", maxsplit=1)[0].strip()
    return (stem or "Campaign")[:MAX_CAMPAIGN_NAME_LENGTH]


def get_campaign(deps: CampaignDeps, campaign_id: CampaignId) -> Campaign | None:
    return deps.campaigns.get(campaign_id)


def required_campaign(deps: CampaignDeps, campaign_id: CampaignId) -> Campaign:
    campaign = deps.campaigns.get(campaign_id)
    if campaign is None:
        raise ProgrammerError("Campaign disappeared during its own transaction.")
    return campaign


def cancel_drafts(deps: CampaignDeps, now: datetime) -> None:
    drafts = [
        campaign
        for campaign in deps.campaigns.list_recent(CAMPAIGN_SCAN_LIMIT)
        if campaign.status is CampaignStatus.DRAFT
    ]
    for draft in drafts:
        cancel_campaign_rows(deps, draft, now, "replaced")


def cancel_campaign_rows(
    deps: CampaignDeps, campaign: Campaign, now: datetime, reason: str
) -> int:
    cancelled = 0
    for row in deps.recipients.list_for_campaign(campaign.id):
        if row.status in (RecipientStatus.PENDING, RecipientStatus.SCHEDULED):
            moved = deps.recipients.transition(
                TransitionRequest(row.id, row.status, RecipientStatus.CANCELLED, now)
            )
            cancelled += 1 if moved else 0
    deps.campaigns.set_status(campaign.id, CampaignStatus.CANCELLED)
    deps.audit.append(
        now,
        "client",
        "campaign_cancelled",
        {
            "campaign_id": str(int(campaign.id)),
            "cancelled": str(cancelled),
            "reason": reason,
        },
    )
    return cancelled


def review(
    deps: CampaignDeps, campaign_id: CampaignId
) -> Result[Review, CampaignFailure]:
    campaign = deps.campaigns.get(campaign_id)
    if campaign is None:
        return Err(CampaignFailure(CampaignFailureKind.NOT_FOUND))
    if campaign.status is not CampaignStatus.DRAFT:
        return Err(CampaignFailure(CampaignFailureKind.NOT_DRAFT))
    pending = pending_recipients(deps, campaign_id)
    if not pending:
        return Err(CampaignFailure(CampaignFailureKind.NO_RECIPIENTS))
    if deps.user_config.current() is None:
        return Err(CampaignFailure(CampaignFailureKind.NOT_CONFIGURED))
    preview = render_preview(deps, campaign, pending[0])
    if isinstance(preview, Err):
        failure = CampaignFailure(
            CampaignFailureKind.RENDER_FAILED, detail=preview.error.kind.value
        )
        return Err(failure)
    plan = plan_for(deps, tuple(row.id for row in pending), deps.clock.now())
    sandbox = campaign_sandbox_decision(deps, pending)
    return Ok(
        Review(
            campaign,
            preview.value,
            len(pending),
            day_plans(deps, plan),
            len(plan.unplaced),
            sandbox.is_test_mode,
            sandbox.reason if not sandbox.allowed else "",
        )
    )


def render_preview(
    deps: CampaignDeps, campaign: Campaign, recipient: Recipient
) -> Result[RenderedMessage, RenderFailure]:
    token = make_unsubscribe_token(
        recipient.email, campaign.id, deps.unsubscribe_secret
    )
    config = deps.user_config.current()
    if config is None:
        return Err(RenderFailure(RenderErrorKind.MISSING_COMPANY_NAME))
    request = RenderRequest(
        campaign.subject_snapshot,
        campaign.body_snapshot,
        NewRecipient(
            recipient.email,
            recipient.list_type,
            recipient.first_name,
            recipient.last_name,
            recipient.company,
        ),
        sender_identity(config),
        unsubscribe_url(deps.public_base_url, token),
    )
    return render_message(request)


def schedule_campaign(
    deps: CampaignDeps, campaign_id: CampaignId
) -> Result[Campaign, CampaignFailure]:
    campaign = deps.campaigns.get(campaign_id)
    if campaign is None:
        return Err(CampaignFailure(CampaignFailureKind.NOT_FOUND))
    if campaign.status is not CampaignStatus.DRAFT:
        return Err(CampaignFailure(CampaignFailureKind.NOT_DRAFT))
    pending = pending_recipients(deps, campaign_id)
    if not pending:
        return Err(CampaignFailure(CampaignFailureKind.NO_RECIPIENTS))
    sandbox = campaign_sandbox_decision(deps, pending)
    blocked = schedule_blocked(deps, campaign, sandbox)
    if blocked is not None:
        return Err(blocked)
    now = deps.clock.now()
    plan = plan_for(deps, tuple(row.id for row in pending), now)
    if plan.unplaced:
        return Err(
            CampaignFailure(CampaignFailureKind.UNPLACED, count=len(plan.unplaced))
        )
    with deps.transactions.transaction():
        deps.recipients.schedule(
            tuple((send.recipient_id, send.send_at) for send in plan.sends)
        )
        if plan.first_send_day is not None:
            deps.app_state.set_first_send_day(plan.first_send_day)
        deps.campaigns.set_status(campaign_id, CampaignStatus.SCHEDULED)
        deps.audit.append(
            now,
            "client",
            "campaign_scheduled",
            {
                "campaign_id": str(int(campaign_id)),
                "total": str(len(pending)),
                "days": str(len(day_plans(deps, plan))),
                "mode": sandbox.mode.value,
            },
        )
    return Ok(required_campaign(deps, campaign_id))


def pause_sending(deps: CampaignDeps) -> None:
    with deps.transactions.transaction():
        deps.app_state.set_paused(True)
        deps.audit.append(deps.clock.now(), "client", "sending_paused", {})


def resume_sending(deps: CampaignDeps) -> int:
    with deps.transactions.transaction():
        deps.app_state.set_paused(False)
        deps.app_state.set_paused_by_guard(False)
        deps.audit.append(deps.clock.now(), "client", "sending_resumed", {})
    return replan_overdue(deps.sending_deps, force=True)


def cancel_campaign(
    deps: CampaignDeps, campaign_id: CampaignId
) -> Result[Campaign, CampaignFailure]:
    campaign = deps.campaigns.get(campaign_id)
    if campaign is None:
        return Err(CampaignFailure(CampaignFailureKind.NOT_FOUND))
    if campaign.status not in CANCELLABLE_STATUSES:
        return Err(CampaignFailure(CampaignFailureKind.NOT_CANCELLABLE))
    with deps.transactions.transaction():
        cancel_campaign_rows(deps, campaign, deps.clock.now(), "client")
    return Ok(required_campaign(deps, campaign_id))


def schedule_blocked(
    deps: CampaignDeps, campaign: Campaign, sandbox: SandboxDecision
) -> CampaignFailure | None:
    preflight = queue_preflight_failure(deps, campaign)
    if preflight is not None:
        return preflight
    if sandbox.allowed:
        return None
    return CampaignFailure(
        CampaignFailureKind.SANDBOX_BLOCKED,
        count=sandbox.unverified_count,
        detail=sandbox.reason,
    )
