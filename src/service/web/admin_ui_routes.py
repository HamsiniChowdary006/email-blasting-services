import hmac
from collections.abc import Callable
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import FormData

from mailer.domain.errors import Err, Result
from service.application import activation, review
from service.application.types import Failure, ServiceDeps
from service.domain.activation import ChecklistItem
from service.domain.records import Account, AccountId, encode_token, token_hash
from service.web import admin_ui_pages as pages
from service.web import parsing
from service.web.admin_routes import (
    ADMIN_COOKIE,
    admin_enabled,
    csrf_token,
    is_admin,
    make_admin_cookie,
)

ANON_CSRF_COOKIE = "service_admin_csrf"
HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_UNAVAILABLE = 503


def admin_ui_router(deps: ServiceDeps) -> APIRouter:
    router = APIRouter()
    register_pages(router, deps)
    register_session(router, deps)
    register_actions(router, deps)
    return router


def register_pages(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/admin")
    async def admin_home(request: Request) -> Response:
        if not admin_enabled(deps):
            return disabled_page(deps)
        if is_admin(deps, request):
            context = pages.dashboard_context(
                deps, session_csrf(deps, request), notice(request), error(request)
            )
            return pages.render("admin_dashboard.html", HTTP_OK, context)
        return login_page(deps, request, error(request), HTTP_OK)

    @router.get("/admin/ui/accounts")
    async def accounts_page(request: Request) -> Response:
        return guarded_page(
            deps, request, "admin_accounts.html", pages.accounts_context
        )

    @router.get("/admin/ui/review")
    async def review_page(request: Request) -> Response:
        return guarded_page(deps, request, "admin_review.html", pages.review_context)

    register_activation_page(router, deps)

    @router.get("/admin/ui/audit")
    async def audit_page(request: Request) -> Response:
        return guarded_page(deps, request, "admin_audit.html", pages.audit_context)


def register_activation_page(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/admin/ui/accounts/{account_id}/activation")
    async def activation_page(
        account_id: parsing.BoundedId, request: Request
    ) -> Response:
        if not admin_enabled(deps):
            return disabled_page(deps)
        if not is_admin(deps, request):
            return RedirectResponse("/admin", status_code=HTTP_REDIRECT)
        account = deps.accounts.get(AccountId(account_id))
        if account is None:
            return redirect_error("/admin/ui/accounts", "No such account.")
        context = pages.activation_context(
            deps, session_csrf(deps, request), notice(request), error(request), account
        )
        return pages.render("admin_activation.html", HTTP_OK, context)


def register_session(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/ui/login")
    async def login(request: Request) -> Response:
        if not admin_enabled(deps):
            return disabled_page(deps)
        form = await request.form()
        if not valid_anon_csrf(deps, request, form):
            return message_page(
                deps, HTTP_FORBIDDEN, "CSRF check failed. Reload and retry."
            )
        if not deps.rate_limiter.allow(
            f"admin-login:{parsing.client_ip(request)}", 10, 900
        ):
            return login_page(deps, request, "Too many attempts. Wait and retry.", 429)
        supplied = form_text(form, "admin_token")
        if not hmac.compare_digest(token_hash(supplied), deps.config.admin_token_hash):
            review.audit_admin(deps, "admin_ui_login_failed", "bad token")
            return login_page(
                deps, request, "That admin token did not work.", HTTP_UNAUTHORIZED
            )
        review.audit_admin(deps, "admin_ui_login", "signed in")
        response = RedirectResponse("/admin", status_code=HTTP_REDIRECT)
        response.set_cookie(
            ADMIN_COOKIE,
            make_admin_cookie(deps),
            httponly=True,
            secure=deps.config.cookie_secure,
            samesite="strict",
        )
        return response

    @router.post("/admin/ui/logout")
    async def logout(request: Request) -> Response:
        form = await request.form()
        if not is_admin(deps, request):
            return RedirectResponse("/admin", status_code=HTTP_REDIRECT)
        if not valid_session_csrf(deps, request, form):
            return message_page(
                deps, HTTP_FORBIDDEN, "CSRF check failed. Reload and retry."
            )
        review.audit_admin(deps, "admin_ui_logout", "signed out")
        response = RedirectResponse("/admin", status_code=HTTP_REDIRECT)
        response.delete_cookie(ADMIN_COOKIE, httponly=True, samesite="strict")
        return response


def register_actions(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/ui/accounts/{account_id}/review")
    async def decide(account_id: parsing.BoundedId, request: Request) -> Response:
        form = await request.form()
        denied = action_denied(deps, request, form)
        if denied is not None:
            return denied
        decision = form_text(form, "decision")
        note = form_text(form, "note").strip()
        if decision not in ("approve", "reject") or not note:
            return redirect_error(
                "/admin/ui/review", "Choose approve or reject and write a review note."
            )
        result = review.decide_review(
            deps, AccountId(account_id), decision == "approve", note
        )
        return action_result(result, "/admin/ui/review", f"Account {decision}d.")

    register_activation_actions(router, deps)

    @router.post("/admin/ui/accounts/{account_id}/suspend")
    async def suspend(account_id: parsing.BoundedId, request: Request) -> Response:
        form = await request.form()
        denied = action_denied(deps, request, form)
        if denied is not None:
            return denied
        note = form_text(form, "note").strip()
        if not note:
            return redirect_error("/admin/ui/accounts", "Write a suspend note.")
        result = review.suspend_account(deps, AccountId(account_id), note)
        return action_result(result, "/admin/ui/accounts", "Account suspended.")

    @router.post("/admin/ui/accounts/{account_id}/reinstate")
    async def reinstate(account_id: parsing.BoundedId, request: Request) -> Response:
        form = await request.form()
        denied = action_denied(deps, request, form)
        if denied is not None:
            return denied
        result = review.reinstate_account(deps, AccountId(account_id))
        return action_result(result, "/admin/ui/accounts", "Account reactivated.")


def register_activation_actions(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/ui/accounts/{account_id}/checklist")
    async def sign_off(account_id: parsing.BoundedId, request: Request) -> Response:
        form = await request.form()
        denied = action_denied(deps, request, form)
        if denied is not None:
            return denied
        sign_offs = tuple(
            (item, form_text(form, f"evidence_{item.value}"))
            for item in ChecklistItem
            if form_text(form, f"sign_{item.value}") == "1"
        )
        result = activation.sign_off_checklist(deps, AccountId(account_id), sign_offs)
        target = f"/admin/ui/accounts/{account_id}/activation"
        if isinstance(result, Err):
            return redirect_error(target, result.error.message)
        return RedirectResponse(
            f"{target}?notice=Checklist+sign-off+saved.", status_code=HTTP_REDIRECT
        )

    @router.post("/admin/ui/accounts/{account_id}/activation-notice")
    async def issue_notice(account_id: parsing.BoundedId, request: Request) -> Response:
        form = await request.form()
        denied = action_denied(deps, request, form)
        if denied is not None:
            return denied
        result = activation.issue_activation_notice(
            deps, AccountId(account_id), form_text(form, "reference")
        )
        target = f"/admin/ui/accounts/{account_id}/activation"
        if isinstance(result, Err):
            return redirect_error(target, result.error.message)
        return RedirectResponse(
            f"{target}?notice=Activation+Notice+recorded.",
            status_code=HTTP_REDIRECT,
        )


ContextBuilder = Callable[[ServiceDeps, str, str, str], dict[str, object]]


def guarded_page(
    deps: ServiceDeps, request: Request, template: str, build: ContextBuilder
) -> Response:
    if not admin_enabled(deps):
        return disabled_page(deps)
    if not is_admin(deps, request):
        return RedirectResponse("/admin", status_code=HTTP_REDIRECT)
    context = build(deps, session_csrf(deps, request), notice(request), error(request))
    return pages.render(template, HTTP_OK, context)


def login_page(
    deps: ServiceDeps, request: Request, message: str, status: int
) -> HTMLResponse:
    anon = request.cookies.get(ANON_CSRF_COOKIE, "")
    fresh = not anon
    if fresh:
        anon = encode_token(deps.secrets.token_bytes(16))
    context = pages.base_context(deps, csrf_token(deps, anon), False, "", message)
    response = pages.render("admin_login.html", status, context)
    if fresh:
        response.set_cookie(
            ANON_CSRF_COOKIE,
            anon,
            httponly=True,
            secure=deps.config.cookie_secure,
            samesite="strict",
        )
    return response


def disabled_page(deps: ServiceDeps) -> HTMLResponse:
    context = pages.base_context(deps, "", False, "", "")
    return pages.render("admin_disabled.html", HTTP_UNAVAILABLE, context)


def message_page(deps: ServiceDeps, status: int, message: str) -> HTMLResponse:
    context = pages.base_context(deps, "", False, "", message)
    return pages.render("admin_login.html", status, context)


def action_denied(
    deps: ServiceDeps, request: Request, form: FormData
) -> Response | None:
    if not admin_enabled(deps):
        return disabled_page(deps)
    if not is_admin(deps, request):
        return RedirectResponse("/admin", status_code=HTTP_REDIRECT)
    if not valid_session_csrf(deps, request, form):
        return message_page(
            deps, HTTP_FORBIDDEN, "CSRF check failed. Reload and retry."
        )
    return None


def action_result(
    result: Result[Account, Failure], target: str, done: str
) -> RedirectResponse:
    if isinstance(result, Err):
        return redirect_error(target, result.error.message)
    return RedirectResponse(f"{target}?notice={quote(done)}", status_code=HTTP_REDIRECT)


def redirect_error(target: str, message: str) -> RedirectResponse:
    return RedirectResponse(
        f"{target}?error={quote(message)}", status_code=HTTP_REDIRECT
    )


def session_csrf(deps: ServiceDeps, request: Request) -> str:
    return csrf_token(deps, request.cookies.get(ADMIN_COOKIE, ""))


def valid_session_csrf(deps: ServiceDeps, request: Request, form: FormData) -> bool:
    return hmac.compare_digest(
        session_csrf(deps, request), form_text(form, "csrf_token")
    )


def valid_anon_csrf(deps: ServiceDeps, request: Request, form: FormData) -> bool:
    anon = request.cookies.get(ANON_CSRF_COOKIE, "")
    if not anon:
        return False
    return hmac.compare_digest(csrf_token(deps, anon), form_text(form, "csrf_token"))


def form_text(form: FormData, name: str) -> str:
    value = form.get(name)
    return value if isinstance(value, str) else ""


def notice(request: Request) -> str:
    return request.query_params.get("notice", "")[:200]


def error(request: Request) -> str:
    return request.query_params.get("error", "")[:200]
