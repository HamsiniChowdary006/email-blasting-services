from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from mailer.application.admin import (
    AdminFailure,
    AdminFailureKind,
    admin_login,
    admin_logout,
    restore,
    suspend,
    validate_admin_session,
)
from mailer.application.auth import (
    SessionUser,
    make_csrf_token,
    new_csrf_cookie_value,
    verify_csrf,
)
from mailer.domain.errors import Err, Ok
from mailer.web import messages
from mailer.web.admin_context import (
    AdminConfirmPage,
    admin_confirm_context,
    admin_home_context,
)
from mailer.web.auth_routes import (
    HTTP_FORBIDDEN,
    HTTP_OK,
    REDIRECT_STATUS,
    SECONDS_PER_HOUR,
    client_ip,
    set_csrf_cookie,
)
from mailer.web.page_context import (
    ADMIN_SESSION_COOKIE,
    admin_context,
    admin_csrf_basis,
)
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

DEFAULT_LOCKOUT_MINUTES = 15


class AdminRedirect(Exception):
    pass


def make_require_admin(deps: "AppDeps") -> Callable[[Request], SessionUser]:
    def require_admin(request: Request) -> SessionUser:
        result = validate_admin_session(
            deps.admin, request.cookies.get(ADMIN_SESSION_COOKIE, "")
        )
        if isinstance(result, Err):
            raise AdminRedirect()
        return result.value

    return require_admin


def make_require_admin_csrf(deps: "AppDeps") -> Callable[..., None]:
    def require_csrf(request: Request, csrf_token: str = Form("")) -> None:
        if not verify_csrf(deps.auth, admin_csrf_basis(request), csrf_token):
            raise HTTPException(status_code=HTTP_FORBIDDEN, detail=messages.CSRF_ERROR)

    return require_csrf


def set_admin_session_cookie(
    response: Response, raw_session_id: str, deps: "AppDeps"
) -> None:
    response.set_cookie(
        ADMIN_SESSION_COOKIE,
        raw_session_id,
        max_age=deps.admin.config.session_absolute_hours * SECONDS_PER_HOUR,
        path="/",
        httponly=True,
        samesite="lax",
        secure=deps.cookie_secure,
    )


def clear_admin_session_cookie(response: Response, deps: "AppDeps") -> None:
    response.delete_cookie(
        ADMIN_SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=deps.cookie_secure,
    )


def render_admin_login(
    deps: "AppDeps", request: Request, error: str = ""
) -> HTMLResponse:
    basis = admin_csrf_basis(request)
    fresh_value: str | None = None
    if not basis:
        fresh_value = new_csrf_cookie_value(deps.auth)
        basis = fresh_value
    token = make_csrf_token(deps.auth, basis)
    context = admin_context(deps, token)
    context.update(
        {
            "title": messages.ADMIN_TITLE,
            "heading": messages.ADMIN_LOGIN_HEADING,
            "password_label": messages.PASSWORD_LABEL,
            "sign_in_button": messages.SIGN_IN_BUTTON,
            "error_summary_heading": messages.ERROR_SUMMARY_HEADING,
            "error": error,
        }
    )
    response = render_page("admin_login.html", HTTP_OK, context)
    if fresh_value is not None:
        set_csrf_cookie(response, fresh_value, deps)
    return response


def admin_error_message(failure: AdminFailure) -> str:
    if failure.kind is AdminFailureKind.LOCKED:
        retry = failure.retry_minutes
        return messages.locked(retry if retry is not None else DEFAULT_LOCKOUT_MINUTES)
    return messages.ADMIN_INVALID


def make_admin_login_page(deps: "AppDeps") -> Callable[[Request], Response]:
    def admin_login_page(request: Request) -> Response:
        raw = request.cookies.get(ADMIN_SESSION_COOKIE, "")
        if raw:
            result = validate_admin_session(deps.admin, raw)
            if isinstance(result, Ok):
                return RedirectResponse("/admin", status_code=REDIRECT_STATUS)
        return render_admin_login(deps, request)

    return admin_login_page


def make_admin_login_submit(deps: "AppDeps") -> Callable[..., Response]:
    def admin_login_submit(request: Request, password: str = Form("")) -> Response:
        result = admin_login(deps.admin, password, client_ip(request))
        if isinstance(result, Ok):
            response = RedirectResponse("/admin", status_code=REDIRECT_STATUS)
            set_admin_session_cookie(response, result.value.raw_session_id, deps)
            return response
        return render_admin_login(deps, request, admin_error_message(result.error))

    return admin_login_submit


def make_admin_home(
    deps: "AppDeps", require_admin: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def admin_home(
        request: Request,
        user: Annotated[SessionUser, Depends(require_admin)],
    ) -> HTMLResponse:
        notice_key = request.query_params.get("notice", "")
        context = admin_home_context(deps, request, user, notice_key)
        return render_page("admin.html", HTTP_OK, context)

    return admin_home


def make_suspend_confirm(
    deps: "AppDeps", require_admin: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def suspend_confirm(
        request: Request,
        user: Annotated[SessionUser, Depends(require_admin)],
        reason: str = Form(""),
    ) -> HTMLResponse:
        body = messages.SUSPEND_CONFIRM_BODY
        if reason.strip():
            body = f"{body} Reason: {reason.strip()}"
        context = admin_confirm_context(
            deps,
            request,
            AdminConfirmPage(
                messages.SUSPEND_CONFIRM_HEADING,
                body,
                "/admin/suspend",
                messages.SUSPEND_BUTTON,
                ({"name": "reason", "value": reason},),
            ),
        )
        return render_page("admin_confirm.html", HTTP_OK, context)

    return suspend_confirm


def make_suspend_submit(
    deps: "AppDeps", require_admin: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def suspend_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_admin)],
        reason: str = Form(""),
    ) -> RedirectResponse:
        suspend(deps.admin, reason)
        return RedirectResponse("/admin?notice=suspended", status_code=REDIRECT_STATUS)

    return suspend_submit


def make_restore_confirm(
    deps: "AppDeps", require_admin: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def restore_confirm(
        request: Request,
        user: Annotated[SessionUser, Depends(require_admin)],
    ) -> HTMLResponse:
        context = admin_confirm_context(
            deps,
            request,
            AdminConfirmPage(
                messages.RESTORE_CONFIRM_HEADING,
                messages.RESTORE_CONFIRM_BODY,
                "/admin/restore",
                messages.RESTORE_BUTTON,
            ),
        )
        return render_page("admin_confirm.html", HTTP_OK, context)

    return restore_confirm


def make_restore_submit(
    deps: "AppDeps", require_admin: Callable[[Request], SessionUser]
) -> Callable[..., RedirectResponse]:
    def restore_submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_admin)],
    ) -> RedirectResponse:
        restore(deps.admin)
        return RedirectResponse("/admin?notice=restored", status_code=REDIRECT_STATUS)

    return restore_submit


def make_admin_logout(deps: "AppDeps") -> Callable[[Request], RedirectResponse]:
    def admin_logout_submit(request: Request) -> RedirectResponse:
        admin_logout(deps.admin, request.cookies.get(ADMIN_SESSION_COOKIE, ""))
        response = RedirectResponse("/admin/login", status_code=REDIRECT_STATUS)
        clear_admin_session_cookie(response, deps)
        set_csrf_cookie(response, new_csrf_cookie_value(deps.auth), deps)
        return response

    return admin_logout_submit


def create_admin_router(deps: "AppDeps") -> APIRouter:
    require_admin = make_require_admin(deps)
    require_csrf = make_require_admin_csrf(deps)
    guarded = [Depends(require_admin), Depends(require_csrf)]
    router = APIRouter()
    router.add_api_route(
        "/admin/login",
        make_admin_login_page(deps),
        methods=["GET"],
        response_class=HTMLResponse,
    )
    router.add_api_route(
        "/admin/login",
        make_admin_login_submit(deps),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_csrf)],
    )
    router.add_api_route(
        "/admin",
        make_admin_home(deps, require_admin),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_admin)],
    )
    router.add_api_route(
        "/admin/suspend/confirm",
        make_suspend_confirm(deps, require_admin),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/admin/suspend",
        make_suspend_submit(deps, require_admin),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/admin/restore/confirm",
        make_restore_confirm(deps, require_admin),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=guarded,
    )
    router.add_api_route(
        "/admin/restore",
        make_restore_submit(deps, require_admin),
        methods=["POST"],
        dependencies=guarded,
    )
    router.add_api_route(
        "/admin/logout",
        make_admin_logout(deps),
        methods=["POST"],
        dependencies=guarded,
    )
    return router
