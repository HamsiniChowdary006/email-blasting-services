from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from mailer.application.auth import SessionUser
from mailer.application.campaigns import (
    current_draft,
    current_template,
    get_campaign,
    reset_template,
    save_template,
    skipped_export,
    upload_list,
    upload_outcome_for,
)
from mailer.application.campaigns_types import (
    UploadOutcome,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.records import ListType
from mailer.domain.values import CampaignId
from mailer.web import messages
from mailer.web.auth_routes import (
    HTTP_OK,
    make_require_client,
    make_require_csrf,
)
from mailer.web.campaign_actions import create_campaign_actions_router
from mailer.web.dashboard_routes import csv_response
from mailer.web.page_context import (
    client_context,
    redirect,
)
from mailer.web.rendering import render_page
from mailer.web.review_routes import create_review_router

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

HTTP_NOT_FOUND = 404


def report_context(outcome: UploadOutcome) -> dict[str, object]:
    report = outcome.report
    kept = len(report.kept)
    return {
        "campaign_id": int(outcome.campaign.id),
        "kept": kept,
        "kept_text": (
            messages.people_will_be_emailed(kept) if kept else messages.NO_PEOPLE
        ),
        "skipped_text": messages.skipped_summary(report.skipped),
        "split_text": messages.list_split(
            report.count_kept(ListType.COLD), report.count_kept(ListType.OPT_IN)
        ),
        "can_continue": kept > 0,
        "has_skipped": len(report.skipped) > 0,
    }


@dataclass(frozen=True)
class Step1Page:
    subject: str
    body: str
    error: str = ""
    notice_key: str = ""
    outcome: UploadOutcome | None = None


def step1_context(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    page: Step1Page,
) -> dict[str, object]:
    subject = page.subject
    body = page.body
    error = page.error
    notice_key = page.notice_key
    outcome = page.outcome
    context = client_context(deps, request, user, "template")
    config = deps.user_config.current()
    context.update(
        {
            "heading": messages.STEP1_HEADING,
            "message_heading": messages.MESSAGE_HEADING,
            "subject_label": messages.SUBJECT_LABEL,
            "body_label": messages.BODY_LABEL,
            "placeholder_help": messages.PLACEHOLDER_HELP,
            "reset_button": messages.RESET_BUTTON,
            "save_button": messages.SAVE_BUTTON,
            "footer_heading": messages.FOOTER_HEADING,
            "footer_lines": messages.footer_lines(
                config.business_name if config else "",
                config.postal_address if config else "",
            ),
            "list_heading": messages.LIST_HEADING,
            "upload_label": messages.UPLOAD_LABEL,
            "upload_help": messages.upload_help(deps.campaigns.limits.max_valid_rows),
            "example_link": messages.EXAMPLE_LINK,
            "upload_button": messages.UPLOAD_BUTTON,
            "report_heading": messages.REPORT_HEADING,
            "skipped_download": messages.SKIPPED_DOWNLOAD,
            "continue_button": messages.CONTINUE_BUTTON,
            "different_file": messages.DIFFERENT_FILE,
            "subject": subject,
            "body": body,
            "error": error,
            "notice": messages.notice_text(notice_key),
            "notice_error": messages.notice_error_text(notice_key),
            "report": report_context(outcome) if outcome is not None else None,
        }
    )
    return context


def current_outcome(deps: "AppDeps") -> UploadOutcome | None:
    draft = current_draft(deps.campaigns)
    if draft is None:
        return None
    return upload_outcome_for(deps.campaigns, draft)


def render_step1(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    page: Step1Page,
) -> HTMLResponse:
    chosen = page.outcome if page.outcome is not None else current_outcome(deps)
    resolved = Step1Page(
        subject=page.subject,
        body=page.body,
        error=page.error,
        notice_key=page.notice_key,
        outcome=chosen,
    )
    context = step1_context(deps, request, user, resolved)
    return render_page("step1.html", HTTP_OK, context)


def make_step1_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def step1_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        template = current_template(deps.campaigns)
        notice_key = request.query_params.get("notice", "")
        return render_step1(
            deps,
            request,
            user,
            Step1Page(template.subject, template.body_text, notice_key=notice_key),
        )

    return step1_page


def make_template_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def template_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        subject: str = Form(""),
        body: str = Form(""),
    ) -> Response:
        result = save_template(deps.campaigns, subject, body)
        if isinstance(result, Ok):
            return redirect("/step1?notice=template_saved")
        return render_step1(
            deps,
            request,
            user,
            Step1Page(subject, body, error=messages.template_error(result.error)),
        )

    return template_submit


def make_template_reset(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def template_reset(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> RedirectResponse:
        reset_template(deps.campaigns)
        return redirect("/step1?notice=template_reset")

    return template_reset


def make_upload_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def upload_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        file: Annotated[UploadFile, File()],
    ) -> HTMLResponse:
        template = current_template(deps.campaigns)
        limit = deps.campaigns.limits.max_file_bytes
        data = file.file.read(limit + 1)
        result = upload_list(deps.campaigns, file.filename or "", data)
        if isinstance(result, Err):
            error = messages.import_error(
                result.error, deps.campaigns.limits.max_valid_rows
            )
            return render_step1(
                deps,
                request,
                user,
                Step1Page(template.subject, template.body_text, error=error),
            )
        return render_step1(
            deps,
            request,
            user,
            Step1Page(template.subject, template.body_text, outcome=result.value),
        )

    return upload_submit


def make_example_csv(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def example_csv_download(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        return csv_response(deps.campaigns.exporter.example_csv(), "example-list.csv")

    return example_csv_download


def make_skipped_csv(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def skipped_csv_download(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
        campaign_id: int,
    ) -> Response:
        campaign = get_campaign(deps.campaigns, CampaignId(campaign_id))
        if campaign is None:
            raise HTTPException(status_code=HTTP_NOT_FOUND)
        return csv_response(
            skipped_export(deps.campaigns, campaign.id), "skipped-rows.csv"
        )

    return skipped_csv_download


def create_campaign_router(deps: "AppDeps") -> APIRouter:
    require_client = make_require_client(deps)
    require_csrf = make_require_csrf(deps)
    router = APIRouter()
    add_read_routes(router, deps, require_client)
    add_write_routes(router, deps, require_client, require_csrf)
    router.include_router(
        create_campaign_actions_router(deps, require_client, require_csrf)
    )
    router.include_router(create_review_router(deps, require_client))
    return router


def add_read_routes(
    router: APIRouter,
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
) -> None:
    router.add_api_route(
        "/step1",
        make_step1_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/example.csv",
        make_example_csv(deps, require_client),
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/campaigns/{campaign_id}/skipped.csv",
        make_skipped_csv(deps, require_client),
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )


def add_write_routes(
    router: APIRouter,
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    require_csrf: Callable[..., None],
) -> None:
    guarded = [Depends(require_client), Depends(require_csrf)]
    router.add_api_route(
        "/template",
        make_template_submit(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/template/reset",
        make_template_reset(deps, require_client),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/upload",
        make_upload_submit(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
