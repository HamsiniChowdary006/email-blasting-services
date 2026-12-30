from typing import TYPE_CHECKING, Annotated, Callable
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from mailer.application.auth import SessionUser
from mailer.application.campaigns import dashboard, suppression_export, suppression_page
from mailer.application.campaigns_types import DashboardData
from mailer.application.status import status_report
from mailer.domain.records import CampaignStatus
from mailer.domain.states import RecipientStatus
from mailer.domain.values import masked_email
from mailer.web import messages, messages_export, messages_setup
from mailer.web.auth_routes import (
    HTTP_OK,
    make_require_client,
)
from mailer.web.export_routes import register_export_routes
from mailer.web.page_context import (
    client_context,
    format_date,
    format_datetime,
    format_time,
    send_timezone,
)
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

SUPPRESSION_PAGE_SIZE = 50
NEXT_TIMES_LIMIT = 10
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"


def csv_response(text: str, filename: str) -> Response:
    return Response(
        content=text,
        media_type=CSV_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def banner_rows(data: DashboardData, gate_banner: str = "") -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if gate_banner:
        rows.append({"kind": "danger", "text": gate_banner})
    elif data.license_suspended:
        rows.append({"kind": "danger", "text": messages.SUSPENDED_MESSAGE})
    if data.configuration_paused:
        rows.append({"kind": "warning", "text": messages.CONFIGURATION_BANNER})
    elif data.paused_by_guard:
        rows.append({"kind": "warning", "text": messages.GUARD_BANNER})
    elif data.paused:
        rows.append({"kind": "warning", "text": messages.PAUSED_BANNER})
    return rows


def count_rows(data: DashboardData) -> list[dict[str, object]]:
    order = (
        RecipientStatus.SCHEDULED,
        RecipientStatus.SENT,
        RecipientStatus.FAILED,
        RecipientStatus.NEEDS_REVIEW,
        RecipientStatus.SUPPRESSED,
        RecipientStatus.CANCELLED,
        RecipientStatus.PENDING,
        RecipientStatus.SENDING,
    )
    return [
        {
            "label": messages.recipient_status_label(status),
            "count": data.counts.get(status, 0),
        }
        for status in order
        if data.counts.get(status, 0) > 0 or status is RecipientStatus.SCHEDULED
    ]


def recent_rows(deps: "AppDeps", data: DashboardData) -> list[dict[str, str]]:
    timezone = send_timezone(deps)
    rows = []
    for row in data.recent:
        moment = row.sent_at if row.sent_at is not None else row.claimed_at
        rows.append(
            {
                "time": format_datetime(moment, timezone) if moment else "",
                "email": masked_email(row.email),
                "status": messages.recipient_status_label(row.status),
            }
        )
    return rows


def needs_review_rows(data: DashboardData) -> list[dict[str, object]]:
    return [{"id": int(row.id), "email": row.email.value} for row in data.needs_review]


def failed_rows(data: DashboardData) -> list[dict[str, str]]:
    return [
        {
            "email": masked_email(row.email),
            "reason": messages.provider_reason(row.last_error_code),
        }
        for row in data.failed
    ]


def next_times(deps: "AppDeps", data: DashboardData) -> list[str]:
    timezone = send_timezone(deps)
    now = deps.campaigns.clock.now()
    upcoming = [moment for moment in data.today_times if moment >= now]
    shown = upcoming if upcoming else list(data.today_times)
    return [format_time(moment, timezone) for moment in shown[:NEXT_TIMES_LIMIT]]


def dashboard_context(
    deps: "AppDeps", request: Request, user: SessionUser, notice_key: str
) -> dict[str, object]:
    data = dashboard(deps.campaigns)
    timezone = send_timezone(deps)
    context = client_context(deps, request, user, "dashboard")
    context.update(
        {
            "heading": messages.DASHBOARD_HEADING,
            "notice": messages.notice_text(notice_key),
            "notice_error": messages.notice_error_text(notice_key),
            "banners": banner_rows(
                data, messages_setup.banner_text(deps.account_gate.state())
            ),
            "has_campaign": data.campaign is not None,
            "campaign_name": data.campaign.name if data.campaign else "",
            "campaign_id": int(data.campaign.id) if data.campaign else 0,
            "campaign_status": (
                messages.campaign_status_label(data.campaign.status)
                if data.campaign
                else ""
            ),
            "draft_id": int(data.draft.id) if data.draft else 0,
            "today_heading": messages.TODAY_HEADING,
            "overall_heading": messages.OVERALL_HEADING,
            "today_claimed": data.today_claimed,
            "today_planned": data.today_planned,
            "progress_percent": data.today_progress_percent,
            "next_send_label": messages.NEXT_SEND_LABEL,
            "next_send": (
                format_time(data.next_send_at, timezone)
                if data.next_send_at is not None
                else messages.NO_NEXT_SEND
            ),
            "count_rows": count_rows(data),
            "schedule_heading": messages.SCHEDULE_HEADING,
            "timeline_label": messages.TIMELINE_LABEL,
            "next_sends_heading": messages.NEXT_SENDS_HEADING,
            "next_times": next_times(deps, data),
            "recent_heading": messages.RECENT_HEADING,
            "no_recent": messages.NO_RECENT,
            "time_col": messages.TIME_COL,
            "recipient_col": messages.RECIPIENT_COL,
            "status_col": messages.STATUS_COL,
            "recent_rows": recent_rows(deps, data),
            "needs_review_heading": messages.NEEDS_REVIEW_HEADING,
            "needs_review_question": messages.NEEDS_REVIEW_QUESTION,
            "sent_button": messages.SENT_BUTTON,
            "again_button": messages.AGAIN_BUTTON,
            "needs_review_rows": needs_review_rows(data),
            "failed_heading": messages.FAILED_HEADING,
            "no_failed": messages.NO_FAILED,
            "failed_rows": failed_rows(data),
            "pause_button": messages.PAUSE_BUTTON,
            "resume_button": messages.RESUME_BUTTON,
            "cancel_button": messages.CANCEL_BUTTON,
            "can_pause": can_pause(data),
            "can_resume": data.paused or data.paused_by_guard,
            "resume_needs_confirm": data.paused_by_guard,
            "can_cancel": can_cancel(data),
            "empty_text": messages.EMPTY_TEXT,
            "draft_ready_text": messages.DRAFT_READY_TEXT,
            "continue_review": messages.CONTINUE_REVIEW,
            "start_button": messages.START_BUTTON,
            "data_export_heading": messages_export.DATA_EXPORT_HEADING,
            "data_export_explain": messages_export.DATA_EXPORT_EXPLAIN,
            "contacts_export_button": messages_export.CONTACTS_EXPORT_BUTTON,
            "campaigns_export_button": messages_export.CAMPAIGNS_EXPORT_BUTTON,
        }
    )
    return context


def can_pause(data: DashboardData) -> bool:
    return (
        data.campaign is not None
        and data.campaign.status is CampaignStatus.SCHEDULED
        and not data.paused
        and not data.paused_by_guard
    )


def can_cancel(data: DashboardData) -> bool:
    return data.campaign is not None and data.campaign.status in (
        CampaignStatus.DRAFT,
        CampaignStatus.SCHEDULED,
        CampaignStatus.PAUSED,
    )


def make_dashboard_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def dashboard_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        notice_key = request.query_params.get("notice", "")
        context = dashboard_context(deps, request, user, notice_key)
        return render_page("dashboard.html", HTTP_OK, context)

    return dashboard_page


def make_dashboard_fragment(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def dashboard_fragment(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        context = dashboard_context(deps, request, user, "")
        return render_page("dashboard_fragment.html", HTTP_OK, context)

    return dashboard_fragment


def page_number(request: Request) -> int:
    raw = request.query_params.get("page", "1")
    try:
        return max(1, int(raw))
    except ValueError:
        return 1


def suppression_context(
    deps: "AppDeps", request: Request, user: SessionUser
) -> dict[str, object]:
    query = request.query_params.get("q", "").strip().lower()
    page = page_number(request)
    offset = (page - 1) * SUPPRESSION_PAGE_SIZE
    rows, total = suppression_page(deps.campaigns, query, SUPPRESSION_PAGE_SIZE, offset)
    timezone = send_timezone(deps)
    context = client_context(deps, request, user, "suppression")
    start = offset + 1 if rows else 0
    context.update(
        {
            "heading": messages.SUPPRESSION_HEADING,
            "explain": messages.SUPPRESSION_EXPLAIN,
            "search_label": messages.SEARCH_LABEL,
            "search_button": messages.SEARCH_BUTTON,
            "export_button": messages.EXPORT_BUTTON,
            "address_col": messages.ADDRESS_COL,
            "reason_col": messages.REASON_COL,
            "date_col": messages.DATE_COL,
            "query": query,
            "rows": [
                {
                    "email": row.email.value,
                    "reason": messages.suppression_reason_label(row.reason),
                    "date": format_date(row.created_at, timezone),
                }
                for row in rows
            ],
            "empty_text": messages.SUPPRESSION_EMPTY,
            "showing": messages.showing_range(start, offset + len(rows), total),
            "has_previous": page > 1,
            "has_next": offset + len(rows) < total,
            "previous_url": f"/suppression?q={quote(query)}&page={page - 1}",
            "next_url": f"/suppression?q={quote(query)}&page={page + 1}",
            "previous_page": messages.PREVIOUS_PAGE,
            "next_page": messages.NEXT_PAGE,
        }
    )
    return context


def make_suppression_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def suppression_list_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        context = suppression_context(deps, request, user)
        return render_page("suppression.html", HTTP_OK, context)

    return suppression_list_page


def make_suppression_csv(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def suppression_csv_download(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        return csv_response(suppression_export(deps.campaigns), "suppression-list.csv")

    return suppression_csv_download


def status_context(
    deps: "AppDeps", request: Request, user: SessionUser
) -> dict[str, object]:
    timezone = send_timezone(deps)
    rows = []
    for entry in status_report(deps.status):
        at_text = format_datetime(entry.at, timezone) if entry.at else ""
        detail, fix = messages.status_text(entry.key, entry.detail, at_text)
        rows.append(
            {
                "label": messages.status_label(entry.key),
                "ok": entry.ok,
                "badge": messages.STATUS_OK if entry.ok else messages.STATUS_ATTENTION,
                "detail": detail,
                "fix": fix,
            }
        )
    context = client_context(deps, request, user, "status")
    context.update(
        {
            "heading": messages.STATUS_HEADING,
            "intro": messages.STATUS_INTRO,
            "rows": rows,
        }
    )
    return context


def make_status_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def status_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        context = status_context(deps, request, user)
        return render_page("status.html", HTTP_OK, context)

    return status_page


def create_dashboard_router(deps: "AppDeps") -> APIRouter:
    require_client = make_require_client(deps)
    router = APIRouter()
    router.add_api_route(
        "/",
        make_dashboard_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/dashboard/fragment",
        make_dashboard_fragment(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/suppression",
        make_suppression_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/suppression.csv",
        make_suppression_csv(deps, require_client),
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )
    register_export_routes(router, deps, require_client, csv_response)
    router.add_api_route(
        "/status",
        make_status_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    return router
