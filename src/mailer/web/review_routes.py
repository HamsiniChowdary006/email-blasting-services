from datetime import timedelta
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from mailer.application.auth import SessionUser
from mailer.application.campaigns import current_draft, review
from mailer.application.campaigns_types import CampaignFailureKind, Review
from mailer.application.status import StatusItem, status_report
from mailer.domain.errors import Err
from mailer.web import messages
from mailer.web.auth_routes import HTTP_OK
from mailer.web.messages_copy import SEND_NOW_NOTE, send_now_button
from mailer.web.page_context import (
    client_context,
    format_day,
    format_time,
    redirect,
    send_timezone,
    window_text,
)
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps


def entry_blocks(entry: StatusItem, review_data: Review) -> bool:
    if entry.ok or entry.key not in ("sender_verified", "sending_approved"):
        return False
    return not (review_data.sandbox_test_mode and entry.detail == "sandbox")


def config_readiness(deps: "AppDeps", review_data: Review) -> tuple[bool, str]:
    if review_data.sandbox_block_reason:
        return False, messages.sandbox_block_text(review_data.sandbox_block_reason)
    for entry in status_report(deps.status):
        if entry_blocks(entry, review_data):
            return False, messages.status_fix(entry.key, entry.detail)
    banner = messages.SANDBOX_TEST_BANNER if review_data.sandbox_test_mode else ""
    return True, banner


def days_text(deps: "AppDeps", review_data: Review) -> str:
    if not review_data.days:
        return "the next sending day"
    today = deps.campaigns.clock.now().astimezone(send_timezone(deps)).date()
    first = review_data.days[0].day
    if len(review_data.days) == 1:
        return "today" if first == today else format_day(first)
    if first == today and review_data.days[1].day == today + timedelta(days=1):
        return "today and tomorrow"
    return f"{len(review_data.days)} sending days"


def step2_context(
    deps: "AppDeps", request: Request, user: SessionUser, review_data: Review
) -> dict[str, object]:
    timezone = send_timezone(deps)
    ready, fix = config_readiness(deps, review_data)
    preview = review_data.preview
    context = client_context(deps, request, user, "review")
    context.update(
        {
            "heading": messages.STEP2_HEADING,
            "preview_heading": messages.PREVIEW_HEADING,
            "from_label": messages.FROM_LABEL,
            "reply_to_label": messages.REPLY_TO_LABEL,
            "to_label": messages.TO_LABEL,
            "subject_label": messages.SUBJECT_LABEL,
            "from_value": (
                f"{preview.from_name} <{preview.from_address}>"
                if preview.from_name
                else str(preview.from_address)
            ),
            "reply_to_value": str(preview.reply_to),
            "to_value": str(preview.to),
            "subject_value": preview.subject,
            "body_value": preview.text_body,
            "what_heading": messages.WHAT_HEADING,
            "summary": messages.schedule_summary(
                review_data.recipient_count,
                window_text(deps, deps.campaigns.clock.now()),
            ),
            "ramp_note": messages.RAMP_NOTE,
            "day_col": messages.DAY_COL,
            "count_col": messages.COUNT_COL,
            "first_col": messages.FIRST_COL,
            "last_col": messages.LAST_COL,
            "day_rows": [
                {
                    "day": format_day(day.day),
                    "count": day.count,
                    "first": format_time(day.first_at, timezone),
                    "last": format_time(day.last_at, timezone),
                }
                for day in review_data.days
            ],
            "campaign_id": int(review_data.campaign.id),
            "schedule_button": messages.schedule_button(review_data.recipient_count),
            "send_now_button": send_now_button(review_data.recipient_count),
            "send_now_note": SEND_NOW_NOTE,
            "back_button": messages.BACK_BUTTON,
            "config_ready": ready and review_data.unplaced == 0,
            "config_banner": fix if ready else messages.config_not_ready(fix),
            "unplaced_text": messages.UNPLACED_TEXT if review_data.unplaced else "",
            "notice_error": messages.notice_error_text(
                request.query_params.get("notice", "")
            ),
        }
    )
    return context


def make_step2_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def step2_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        draft = current_draft(deps.campaigns)
        if draft is None:
            return redirect("/step1?notice=need_list")
        result = review(deps.campaigns, draft.id)
        if isinstance(result, Err):
            return redirect(step2_failure_path(result.error.kind))
        return render_page(
            "step2.html", HTTP_OK, step2_context(deps, request, user, result.value)
        )

    return step2_page


def step2_failure_path(kind: CampaignFailureKind) -> str:
    if kind is CampaignFailureKind.NO_RECIPIENTS:
        return "/step1?notice=empty_list"
    if kind is CampaignFailureKind.NOT_DRAFT:
        return "/?notice=scheduled"
    if kind is CampaignFailureKind.NOT_APPROVED:
        return "/?notice=sending_locked"
    return "/step1?notice=schedule_failed"


def create_review_router(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> APIRouter:
    router = APIRouter()
    router.add_api_route(
        "/step2",
        make_step2_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    return router
