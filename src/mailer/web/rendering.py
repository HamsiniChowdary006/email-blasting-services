from typing import Mapping

from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from mailer.domain.ports import UserConfigProvider
from mailer.resources import templates_directory
from mailer.web import messages, messages_setup

TEMPLATES = Environment(
    loader=FileSystemLoader(templates_directory()),
    autoescape=select_autoescape(["html"]),
)

DEFAULT_CONTEXT: Mapping[str, object] = {
    "app_name": messages.APP_NAME,
    "status_link": messages.STATUS_LINK,
    "suppression_link": messages.SUPPRESSION_LINK,
    "settings_link": messages.SETTINGS_LINK,
    "ses_setup_link": messages.SES_SETUP_LINK,
    "setup_link": messages_setup.SETUP_LINK,
    "sign_out_button": messages.SIGN_OUT_BUTTON,
    "error_summary_heading": messages.ERROR_SUMMARY_HEADING,
    "template_link": messages.TEMPLATE_LINK,
    "review_link": messages.REVIEW_LINK,
    "dashboard_link": messages.DASHBOARD_LINK,
    "nav_sending_label": messages.NAV_SENDING_LABEL,
    "nav_oversight_label": messages.NAV_OVERSIGHT_LABEL,
    "nav_setup_label": messages.NAV_SETUP_LABEL,
    "signed_in": False,
    "admin_area": False,
    "admin_heading": messages.ADMIN_HEADING,
    "current_page": "",
    "step_two_enabled": False,
    "csrf_token": "",
    "company_name": "",
}


def business_name(user_config: UserConfigProvider) -> str:
    config = user_config.current()
    return config.business_name if config is not None else messages.APP_NAME


def render_page(
    template_name: str, status_code: int, context: Mapping[str, object]
) -> HTMLResponse:
    merged = {**DEFAULT_CONTEXT, **context}
    template = TEMPLATES.get_template(template_name)
    return HTMLResponse(template.render(**merged), status_code=status_code)
