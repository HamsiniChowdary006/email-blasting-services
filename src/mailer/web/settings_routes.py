from collections.abc import Awaitable
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from mailer.application.auth import SessionUser
from mailer.domain.errors import Err, Ok
from mailer.domain.user_config import (
    ConfigFieldError,
    UserConfigDraft,
    draft_from_config,
)
from mailer.web import messages
from mailer.web.auth_routes import HTTP_OK, make_require_client, make_require_csrf
from mailer.web.page_context import client_context, redirect
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

EMPTY_DRAFT = UserConfigDraft("", "", "", "", "", "", "300", "us-east-1", "")


@dataclass
class SettingsForm:
    business_name: str = ""
    business_domain: str = ""
    from_name: str = ""
    from_address: str = ""
    reply_to_address: str = ""
    postal_address: str = ""
    daily_cap: str = ""
    ses_region: str = ""
    ses_access_key_id: str = ""
    ses_secret: str = ""
    remove_ses_secret: str = ""


def form_from_mapping(values: dict[str, object]) -> SettingsForm:
    return SettingsForm(
        **{
            field.name: str(values.get(field.name, ""))
            if isinstance(values.get(field.name, ""), str)
            else ""
            for field in fields(SettingsForm)
        }
    )


def draft_from_form(form: SettingsForm) -> UserConfigDraft:
    return UserConfigDraft(
        business_name=form.business_name,
        business_domain=form.business_domain,
        from_name=form.from_name,
        from_address=form.from_address,
        reply_to_address=form.reply_to_address,
        postal_address=form.postal_address,
        daily_cap=form.daily_cap,
        ses_region=form.ses_region,
        ses_access_key_id=form.ses_access_key_id,
    )


def field_rows(
    draft: UserConfigDraft, errors: dict[str, str]
) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for field in fields(UserConfigDraft):
        rows[field.name] = {
            "name": field.name,
            "label": messages.SETTINGS_FIELD_LABELS[field.name],
            "value": str(getattr(draft, field.name)),
            "error": errors.get(field.name, ""),
        }
    rows["ses_secret"] = {
        "name": "ses_secret",
        "label": messages.SETTINGS_FIELD_LABELS["ses_secret"],
        "value": "",
        "error": errors.get("ses_secret", ""),
    }
    return rows


@dataclass(frozen=True)
class SettingsPage:
    draft: UserConfigDraft
    errors: tuple[ConfigFieldError, ...] = ()
    notice_key: str = ""


def settings_context(
    deps: "AppDeps", request: Request, user: SessionUser, page: SettingsPage
) -> dict[str, object]:
    draft = page.draft
    errors = page.errors
    notice_key = page.notice_key
    error_texts = {
        error.field: messages.settings_field_error(error.field, error.kind.value)
        for error in errors
    }
    context = client_context(deps, request, user, "settings")
    context.update(
        {
            "heading": messages.SETTINGS_HEADING,
            "intro": messages.SETTINGS_INTRO,
            "business_heading": messages.SETTINGS_BUSINESS_HEADING,
            "sender_heading": messages.SETTINGS_SENDER_HEADING,
            "limit_heading": messages.SETTINGS_LIMIT_HEADING,
            "ses_heading": messages.SETTINGS_SES_HEADING,
            "ses_intro": messages.SETTINGS_SES_INTRO,
            "business_domain_help": messages.BUSINESS_DOMAIN_HELP,
            "daily_cap_help": messages.DAILY_CAP_HELP,
            "ses_secret_help": messages.SES_SECRET_HELP,
            "secret_state": (
                messages.SES_SECRET_STORED
                if deps.user_config.secret_stored()
                else messages.SES_SECRET_MISSING
            ),
            "remove_secret_label": messages.REMOVE_SECRET_LABEL,
            "save_button": messages.SAVE_SETTINGS_BUTTON,
            "not_configured": (
                messages.SETTINGS_NOT_CONFIGURED
                if deps.user_config.current() is None
                else ""
            ),
            "notice": messages.notice_text(notice_key),
            "license_warning": license_warning(deps),
            "errors": [error_texts[error.field] for error in errors],
            "fields": field_rows(draft, error_texts),
        }
    )
    return context


def current_draft(deps: "AppDeps") -> UserConfigDraft:
    config = deps.user_config.current()
    if config is not None:
        return draft_from_config(config)
    profile = deps.account_gate.profile()
    if profile is None:
        return EMPTY_DRAFT
    return UserConfigDraft(
        business_name=profile.business_name,
        business_domain=profile.sending_domain,
        from_name=profile.business_name,
        from_address=f"hello@send.{profile.sending_domain}",
        reply_to_address=profile.business_email,
        postal_address="",
        daily_cap="300",
        ses_region="us-east-1",
        ses_access_key_id="",
    )


def license_warning(deps: "AppDeps") -> str:
    profile = deps.account_gate.profile()
    config = deps.user_config.current()
    if profile is None or config is None:
        return ""
    if config.business_domain.value == profile.sending_domain:
        return ""
    return (
        f"Sending is off: these settings use {config.business_domain.value}, "
        f"but your licensed domain is {profile.sending_domain}. "
        "Change the business domain to match your licence."
    )


def make_settings_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def settings_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        page = SettingsPage(
            current_draft(deps), notice_key=request.query_params.get("notice", "")
        )
        context = settings_context(deps, request, user, page)
        return render_page("settings.html", HTTP_OK, context)

    return settings_page


def make_settings_submit(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Awaitable[Response]]:
    async def settings_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        form = form_from_mapping(dict(await request.form()))
        draft = draft_from_form(form)
        result = deps.user_config.save(
            draft, form.ses_secret, form.remove_ses_secret == "1"
        )
        if isinstance(result, Ok):
            return redirect("/settings?notice=settings_saved")
        assert isinstance(result, Err)
        context = settings_context(
            deps, request, user, SettingsPage(draft, result.error)
        )
        return render_page("settings.html", HTTP_OK, context)

    return settings_submit


def create_settings_router(deps: "AppDeps") -> APIRouter:
    require_client = make_require_client(deps)
    require_csrf = make_require_csrf(deps)
    router = APIRouter()
    router.add_api_route(
        "/settings",
        make_settings_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/settings",
        make_settings_submit(deps, require_client),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client), Depends(require_csrf)],
    )
    return router
