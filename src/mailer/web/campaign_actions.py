from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from mailer.application.auth import SessionUser
from mailer.application.campaigns import (
    campaign_counts,
    cancel_campaign,
    get_campaign,
    pause_sending,
    resolve_needs_review,
    resume_sending,
    review,
    schedule_campaign,
)
from mailer.application.campaigns_types import CampaignFailureKind
from mailer.domain.errors import Err, Ok
from mailer.domain.records import Campaign, CampaignStatus
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, RecipientId
from mailer.web import messages
from mailer.web.auth_routes import HTTP_OK
from mailer.web.messages_copy import (
    SEND_NOW_CONFIRM_BODY,
    send_now_button,
    send_now_confirm_heading,
)
from mailer.web.page_context import client_context, redirect
from mailer.web.rendering import render_page
from mailer.web.review_routes import days_text, step2_failure_path

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

HTTP_NOT_FOUND = 404


def confirm_context(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    values: dict[str, object],
) -> dict[str, object]:
    context = client_context(deps, request, user, "")
    context.update(values)
    return context


def make_schedule_confirm(
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    immediate: bool = False,
) -> Callable[..., Response]:
    def schedule_confirm(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        campaign_id: int = Form(...),
    ) -> Response:
        result = review(deps.campaigns, CampaignId(campaign_id))
        if isinstance(result, Err):
            return redirect(step2_failure_path(result.error.kind))
        review_data = result.value
        context = confirm_context(
            deps,
            request,
            user,
            {
                "heading": (
                    send_now_confirm_heading(review_data.recipient_count)
                    if immediate
                    else messages.schedule_confirm_heading(review_data.recipient_count)
                ),
                "body": (
                    SEND_NOW_CONFIRM_BODY
                    if immediate
                    else messages.schedule_confirm_body(days_text(deps, review_data))
                ),
                "action": "/send-now" if immediate else "/schedule",
                "hidden_fields": [{"name": "campaign_id", "value": str(campaign_id)}],
                "confirm_label": (
                    send_now_button(review_data.recipient_count)
                    if immediate
                    else messages.schedule_button(review_data.recipient_count)
                ),
                "cancel_url": "/step2",
                "cancel_label": messages.GO_BACK,
                "danger": False,
            },
        )
        return render_page("confirm.html", HTTP_OK, context)

    return schedule_confirm


def make_schedule_submit(
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    immediate: bool = False,
) -> Callable[..., Response]:
    def schedule_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        campaign_id: int = Form(...),
    ) -> Response:
        result = schedule_campaign(deps.campaigns, CampaignId(campaign_id), immediate)
        if isinstance(result, Ok):
            return redirect(
                "/?notice=sending_now" if immediate else "/?notice=scheduled"
            )
        if result.error.kind is CampaignFailureKind.IMPERSONATION_BLOCKED:
            context = confirm_context(
                deps,
                request,
                user,
                {
                    "error_title": messages.IMPERSONATION_HEADING,
                    "error_message": messages.campaign_screening_error(
                        result.error.screening
                    ),
                    "reference_text": "",
                    "home_link": messages.HOME_LINK,
                },
            )
            return render_page("error.html", HTTP_OK, context)
        if result.error.kind is CampaignFailureKind.SANDBOX_BLOCKED:
            return redirect("/step2?notice=sandbox_blocked")
        if result.error.kind is CampaignFailureKind.UNPLACED:
            return redirect("/step2?notice=schedule_unplaced")
        return redirect(step2_failure_path(result.error.kind))

    return schedule_submit


def make_pause_confirm(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def pause_confirm(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        context = confirm_context(
            deps,
            request,
            user,
            {
                "heading": messages.pause_heading(),
                "body": messages.pause_body(),
                "action": "/pause",
                "hidden_fields": [],
                "confirm_label": messages.PAUSE_BUTTON,
                "cancel_url": "/",
                "cancel_label": messages.GO_BACK,
                "danger": False,
            },
        )
        return render_page("confirm.html", HTTP_OK, context)

    return pause_confirm


def make_pause_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def pause_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> RedirectResponse:
        pause_sending(deps.campaigns)
        return redirect("/?notice=paused")

    return pause_submit


def make_resume_confirm(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def resume_confirm(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        guard = deps.campaigns.app_state.get().paused_by_guard
        context = confirm_context(
            deps,
            request,
            user,
            {
                "heading": messages.resume_heading(),
                "body": messages.resume_body(guard),
                "action": "/resume",
                "hidden_fields": [],
                "confirm_label": messages.RESUME_BUTTON,
                "cancel_url": "/",
                "cancel_label": messages.GO_BACK,
                "danger": False,
            },
        )
        return render_page("confirm.html", HTTP_OK, context)

    return resume_confirm


def make_resume_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def resume_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> RedirectResponse:
        resume_sending(deps.campaigns)
        return redirect("/?notice=resumed")

    return resume_submit


def remaining_count(deps: "AppDeps", campaign: Campaign) -> int:
    counts = campaign_counts(deps.campaigns, campaign.id)
    return counts.get(RecipientStatus.PENDING, 0) + counts.get(
        RecipientStatus.SCHEDULED, 0
    )


def make_cancel_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def cancel_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        campaign_id: int,
    ) -> Response:
        campaign = get_campaign(deps.campaigns, CampaignId(campaign_id))
        if campaign is None:
            raise HTTPException(status_code=HTTP_NOT_FOUND)
        if campaign.status not in (
            CampaignStatus.DRAFT,
            CampaignStatus.SCHEDULED,
            CampaignStatus.PAUSED,
        ):
            return redirect("/?notice=not_cancellable")
        context = confirm_context(
            deps,
            request,
            user,
            {
                "heading": messages.cancel_heading(),
                "body": messages.cancel_body(
                    campaign.name, remaining_count(deps, campaign)
                ),
                "action": f"/campaigns/{campaign_id}/cancel",
                "hidden_fields": [],
                "confirm_label": messages.CANCEL_BUTTON,
                "cancel_url": "/",
                "cancel_label": messages.KEEP_CAMPAIGN,
                "danger": True,
            },
        )
        return render_page("confirm.html", HTTP_OK, context)

    return cancel_page


def make_cancel_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def cancel_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        campaign_id: int,
    ) -> RedirectResponse:
        result = cancel_campaign(deps.campaigns, CampaignId(campaign_id))
        if isinstance(result, Ok):
            return redirect("/?notice=cancelled")
        if result.error.kind is CampaignFailureKind.NOT_FOUND:
            raise HTTPException(status_code=HTTP_NOT_FOUND)
        return redirect("/?notice=not_cancellable")

    return cancel_submit


def make_needs_review_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def needs_review_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        recipient_id: int,
        resolution: str = Form(""),
    ) -> RedirectResponse:
        if resolution not in ("sent", "again"):
            return redirect("/?notice=resolve_failed")
        result = resolve_needs_review(
            deps.campaigns, RecipientId(recipient_id), resolution == "sent"
        )
        if isinstance(result, Ok):
            key = "resolved_sent" if resolution == "sent" else "resolved_again"
            return redirect(f"/?notice={key}")
        if result.error.kind is CampaignFailureKind.CAMPAIGN_CANCELLED:
            return redirect("/?notice=resolve_cancelled")
        return redirect("/?notice=resolve_failed")

    return needs_review_submit


def create_campaign_actions_router(
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    require_csrf: Callable[..., None],
) -> APIRouter:
    guarded = [Depends(require_client), Depends(require_csrf)]
    router = APIRouter()
    router.add_api_route(
        "/campaigns/{campaign_id}/cancel",
        make_cancel_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/schedule/confirm",
        make_schedule_confirm(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/schedule",
        make_schedule_submit(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/send-now/confirm",
        make_schedule_confirm(deps, require_client, immediate=True),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/send-now",
        make_schedule_submit(deps, require_client, immediate=True),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/pause/confirm",
        make_pause_confirm(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/pause",
        make_pause_submit(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/resume/confirm",
        make_resume_confirm(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/resume",
        make_resume_submit(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/campaigns/{campaign_id}/cancel",
        make_cancel_submit(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/needs-review/{recipient_id}",
        make_needs_review_submit(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    return router
