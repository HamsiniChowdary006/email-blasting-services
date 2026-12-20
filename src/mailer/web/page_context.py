from datetime import date, datetime, time
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import RedirectResponse

from mailer.application.auth import SessionUser, make_csrf_token
from mailer.application.campaigns import current_draft
from mailer.web import messages
from mailer.web.auth_routes import CSRF_COOKIE, REDIRECT_STATUS, SESSION_COOKIE
from mailer.web.rendering import business_name

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

ADMIN_SESSION_COOKIE = "mailer_admin_session"


def admin_csrf_basis(request: Request) -> str:
    return request.cookies.get(ADMIN_SESSION_COOKIE) or request.cookies.get(
        CSRF_COOKIE, ""
    )


def redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=REDIRECT_STATUS)


def client_context(
    deps: "AppDeps", request: Request, user: SessionUser, current_page: str
) -> dict[str, object]:
    token = make_csrf_token(deps.auth, request.cookies.get(SESSION_COOKIE, ""))
    return {
        "company_name": business_name(deps.user_config),
        "signed_in": True,
        "admin_area": False,
        "csrf_token": token,
        "signed_in_text": messages.signed_in_as(user.email.value),
        "current_page": current_page,
        "step_two_enabled": current_draft(deps.campaigns) is not None,
        "suppression_link": messages.SUPPRESSION_LINK,
        "settings_link": messages.SETTINGS_LINK,
        "ses_setup_link": messages.SES_SETUP_LINK,
    }


def admin_context(
    deps: "AppDeps", csrf_token: str, admin_signed_in: bool = False
) -> dict[str, object]:
    return {
        "company_name": business_name(deps.user_config),
        "signed_in": False,
        "admin_area": True,
        "admin_signed_in": admin_signed_in,
        "csrf_token": csrf_token,
        "admin_heading": messages.ADMIN_HEADING,
        "sign_out_button": messages.SIGN_OUT_BUTTON,
        "current_page": "",
        "step_two_enabled": False,
    }


def send_timezone(deps: "AppDeps") -> ZoneInfo:
    return deps.campaigns.scheduler_config.timezone


def format_time(moment: datetime, timezone: ZoneInfo) -> str:
    local = moment.astimezone(timezone)
    return local.strftime("%I:%M %p").lstrip("0")


def format_clock(clock_time: time) -> str:
    return clock_time.strftime("%I:%M %p").lstrip("0")


def format_datetime(moment: datetime, timezone: ZoneInfo) -> str:
    local = moment.astimezone(timezone)
    return f"{local.strftime('%a, %b')} {local.day}, {format_time(moment, timezone)}"


def format_day(day: date) -> str:
    return f"{day.strftime('%A, %B')} {day.day}"


def format_date(moment: datetime, timezone: ZoneInfo) -> str:
    local = moment.astimezone(timezone)
    return f"{local.strftime('%b')} {local.day}, {local.year}"


def zone_name(moment: datetime, timezone: ZoneInfo) -> str:
    return moment.astimezone(timezone).tzname() or str(timezone)


def window_text(deps: "AppDeps", now: datetime) -> str:
    config = deps.campaigns.scheduler_config
    start = format_clock(config.window_start)
    end = format_clock(config.window_end)
    return f"{start} and {end} ({zone_name(now, config.timezone)})"
