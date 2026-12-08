from pathlib import Path
from typing import Mapping

from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from mailer.web import messages

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)

DEFAULT_CONTEXT: Mapping[str, object] = {
    "app_name": messages.APP_NAME,
    "status_link": messages.STATUS_LINK,
    "sign_out_button": messages.SIGN_OUT_BUTTON,
    "step_one": messages.STEP_ONE,
    "step_two": messages.STEP_TWO,
    "step_three": messages.STEP_THREE,
    "signed_in": False,
    "csrf_token": "",
    "company_name": "",
}


def render_page(
    template_name: str, status_code: int, context: Mapping[str, object]
) -> HTMLResponse:
    merged = {**DEFAULT_CONTEXT, **context}
    template = TEMPLATES.get_template(template_name)
    return HTMLResponse(template.render(**merged), status_code=status_code)
