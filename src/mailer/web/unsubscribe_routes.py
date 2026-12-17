from typing import Callable

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from mailer.application.unsubscribing import (
    UnsubscribeDeps,
    preview_unsubscribe,
    unsubscribe,
)
from mailer.domain.errors import Err
from mailer.web.rendering import render_page

INVALID_STATUS = 400


def unsubscribe_confirm_page(
    token: str, deps: UnsubscribeDeps, company_name: Callable[[], str]
) -> HTMLResponse:
    preview_result = preview_unsubscribe(token, deps)
    if isinstance(preview_result, Err):
        return render_page("unsubscribe_invalid.html", INVALID_STATUS, {})
    preview = preview_result.value
    if preview.already_unsubscribed:
        return render_page(
            "unsubscribe_done.html", 200, {"company_name": company_name()}
        )
    return render_page(
        "unsubscribe_confirm.html",
        200,
        {
            "company_name": company_name(),
            "masked_email": preview.masked_email,
            "token": token,
        },
    )


def unsubscribe_submit(
    token: str, deps: UnsubscribeDeps, company_name: Callable[[], str]
) -> HTMLResponse:
    outcome_result = unsubscribe(token, deps)
    if isinstance(outcome_result, Err):
        return render_page("unsubscribe_invalid.html", INVALID_STATUS, {})
    return render_page("unsubscribe_done.html", 200, {"company_name": company_name()})


def create_unsubscribe_router(
    deps: UnsubscribeDeps, company_name: Callable[[], str]
) -> APIRouter:
    router = APIRouter()

    @router.get("/unsubscribe/{token}", response_class=HTMLResponse)
    def public_unsubscribe_page(token: str) -> HTMLResponse:
        return unsubscribe_confirm_page(token, deps, company_name)

    @router.post("/unsubscribe/{token}", response_class=HTMLResponse)
    def public_unsubscribe_post(token: str) -> HTMLResponse:
        return unsubscribe_submit(token, deps, company_name)

    return router
