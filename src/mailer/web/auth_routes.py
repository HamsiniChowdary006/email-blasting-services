from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from mailer.application.auth import (
    AuthFailure,
    AuthFailureKind,
    SessionUser,
    login_available,
    logout,
    make_csrf_token,
    new_csrf_cookie_value,
    request_otp,
    validate_session,
    verify_csrf,
    verify_otp,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.records import UserRole
from mailer.web import messages
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

SESSION_COOKIE = "mailer_session"
CSRF_COOKIE = "mailer_csrf"
HTTP_OK = 200
HTTP_FORBIDDEN = 403
REDIRECT_STATUS = 303
SECONDS_PER_HOUR = 3600
WORKER_STALE_SECONDS = 30.0
DEFAULT_LOCKOUT_MINUTES = 15


class LoginRedirect(Exception):
    pass


def client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


def csrf_cookie_value(request: Request) -> str:
    return request.cookies.get(SESSION_COOKIE) or request.cookies.get(CSRF_COOKIE, "")


def make_require_client(deps: "AppDeps") -> Callable[[Request], SessionUser]:
    def require_client(request: Request) -> SessionUser:
        result = validate_session(deps.auth, request.cookies.get(SESSION_COOKIE, ""))
        if isinstance(result, Err) or result.value.role is not UserRole.CLIENT:
            raise LoginRedirect()
        return result.value

    return require_client


def make_require_csrf(deps: "AppDeps") -> Callable[..., None]:
    def require_csrf(request: Request, csrf_token: str = Form("")) -> None:
        if not verify_csrf(deps.auth, csrf_cookie_value(request), csrf_token):
            raise HTTPException(status_code=HTTP_FORBIDDEN, detail=messages.CSRF_ERROR)

    return require_csrf


def cookie_max_age(deps: "AppDeps") -> int:
    return deps.auth.config.session_absolute_hours * SECONDS_PER_HOUR


def set_session_cookie(
    response: Response, raw_session_id: str, deps: "AppDeps"
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        raw_session_id,
        max_age=cookie_max_age(deps),
        path="/",
        httponly=True,
        samesite="lax",
        secure=deps.cookie_secure,
    )


def set_csrf_cookie(response: Response, value: str, deps: "AppDeps") -> None:
    response.set_cookie(
        CSRF_COOKIE,
        value,
        max_age=cookie_max_age(deps),
        path="/",
        httponly=True,
        samesite="lax",
        secure=deps.cookie_secure,
    )


def clear_session_cookie(response: Response, deps: "AppDeps") -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=deps.cookie_secure,
    )


@dataclass(frozen=True)
class LoginPage:
    state: str
    email: str = ""
    error: str = ""
    notice: str = ""
    rotate_csrf: bool = False


def login_context(
    deps: "AppDeps", page: LoginPage, csrf_token: str
) -> dict[str, object]:
    config = deps.auth.config
    return {
        "company_name": deps.company_name,
        "login_title": messages.LOGIN_TITLE,
        "heading": messages.LOGIN_HEADING,
        "code_heading": messages.code_heading(config.otp_digits),
        "email_label": messages.EMAIL_LABEL,
        "code_label": messages.CODE_LABEL,
        "send_code_button": messages.SEND_CODE_BUTTON,
        "sign_in_button": messages.SIGN_IN_BUTTON,
        "resend_button": messages.RESEND_BUTTON,
        "resend_text": messages.resend_text(config.resend_cooldown_seconds),
        "suspended_message": messages.SUSPENDED_MESSAGE,
        "error_summary_heading": messages.ERROR_SUMMARY_HEADING,
        "state": page.state,
        "email": page.email,
        "error": page.error,
        "notice": page.notice,
        "suspended": not login_available(deps.auth),
        "csrf_token": csrf_token,
    }


def render_login(deps: "AppDeps", request: Request, page: LoginPage) -> HTMLResponse:
    basis = csrf_cookie_value(request)
    fresh_value: str | None = None
    if page.rotate_csrf or not basis:
        fresh_value = new_csrf_cookie_value(deps.auth)
        basis = fresh_value
    token = make_csrf_token(deps.auth, basis)
    context = login_context(deps, page, token)
    response = render_page("login.html", HTTP_OK, context)
    if fresh_value is not None:
        set_csrf_cookie(response, fresh_value, deps)
    return response


def verify_error_message(failure: AuthFailure) -> str:
    if failure.kind is AuthFailureKind.INVALID_CODE:
        if failure.attempts_left is not None:
            return messages.wrong_code(failure.attempts_left)
        return messages.INVALID_CODE
    if failure.kind is AuthFailureKind.EXPIRED:
        return messages.EXPIRED_CODE
    if failure.kind is AuthFailureKind.LOCKED:
        retry = failure.retry_minutes
        return messages.locked(retry if retry is not None else DEFAULT_LOCKOUT_MINUTES)
    if failure.kind is AuthFailureKind.SUSPENDED:
        return messages.SUSPENDED_MESSAGE
    return messages.INVALID_CODE


def worker_heartbeat_age(deps: "AppDeps") -> float | None:
    if deps.worker_heartbeat is None:
        return None
    heartbeat = deps.worker_heartbeat()
    if heartbeat is None:
        return None
    age = (deps.auth.clock.now() - heartbeat).total_seconds()
    return max(age, 0.0)


def worker_stale(deps: "AppDeps", age: float | None) -> bool:
    if deps.worker_heartbeat is None:
        return False
    if age is None:
        return True
    return age > WORKER_STALE_SECONDS


def health_payload(deps: "AppDeps") -> dict[str, object]:
    database_ok = deps.database_ping()
    license_active = login_available(deps.auth)
    age = worker_heartbeat_age(deps)
    degraded = not database_ok or not license_active or worker_stale(deps, age)
    return {
        "database": "ok" if database_ok else "error",
        "worker_heartbeat_age_seconds": age,
        "license": "active" if license_active else "suspended",
        "status": "degraded" if degraded else "ok",
    }


def make_login_page(deps: "AppDeps") -> Callable[[Request], Response]:
    def login_page(request: Request) -> Response:
        raw_session_id = request.cookies.get(SESSION_COOKIE, "")
        if raw_session_id:
            result = validate_session(deps.auth, raw_session_id)
            if isinstance(result, Ok) and result.value.role is UserRole.CLIENT:
                return RedirectResponse("/", status_code=REDIRECT_STATUS)
        state = "code" if request.query_params.get("code") == "1" else "email"
        page = LoginPage(state, rotate_csrf=bool(raw_session_id))
        response = render_login(deps, request, page)
        if raw_session_id:
            clear_session_cookie(response, deps)
        return response

    return login_page


def make_login_submit(deps: "AppDeps") -> Callable[..., HTMLResponse]:
    def login_submit(request: Request, email: str = Form("")) -> HTMLResponse:
        request_otp(deps.auth, email, client_ip(request))
        page = LoginPage("code", email=email.strip(), notice=messages.GENERIC_CODE_SENT)
        return render_login(deps, request, page)

    return login_submit


def make_login_verify(deps: "AppDeps") -> Callable[..., Response]:
    def login_verify(
        request: Request, email: str = Form(""), code: str = Form("")
    ) -> Response:
        result = verify_otp(deps.auth, email, code, client_ip(request))
        if isinstance(result, Ok):
            response = RedirectResponse("/", status_code=REDIRECT_STATUS)
            set_session_cookie(response, result.value.raw_session_id, deps)
            return response
        error = verify_error_message(result.error)
        page = LoginPage("code", email=email.strip(), error=error)
        return render_login(deps, request, page)

    return login_verify


def make_home_page(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def home_page(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        token = make_csrf_token(deps.auth, request.cookies.get(SESSION_COOKIE, ""))
        context: dict[str, object] = {
            "company_name": deps.company_name,
            "signed_in": True,
            "csrf_token": token,
            "heading": messages.HOME_HEADING,
            "signed_in_text": messages.signed_in_as(user.email.value),
            "status_label": messages.HOME_STATUS_LABEL,
            "status_active": messages.HOME_STATUS_ACTIVE,
            "next_steps": messages.HOME_NEXT_STEPS,
        }
        return render_page("home.html", HTTP_OK, context)

    return home_page


def make_logout_submit(deps: "AppDeps") -> Callable[[Request], RedirectResponse]:
    def logout_submit(request: Request) -> RedirectResponse:
        logout(deps.auth, request.cookies.get(SESSION_COOKIE, ""))
        response = RedirectResponse("/login", status_code=REDIRECT_STATUS)
        clear_session_cookie(response, deps)
        set_csrf_cookie(response, new_csrf_cookie_value(deps.auth), deps)
        return response

    return logout_submit


def make_healthz(deps: "AppDeps") -> Callable[[], JSONResponse]:
    def healthz() -> JSONResponse:
        return JSONResponse(health_payload(deps))

    return healthz


def create_auth_router(deps: "AppDeps") -> APIRouter:
    require_client = make_require_client(deps)
    require_csrf = make_require_csrf(deps)
    router = APIRouter()
    router.add_api_route(
        "/login", make_login_page(deps), methods=["GET"], response_class=HTMLResponse
    )
    router.add_api_route(
        "/login",
        make_login_submit(deps),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_csrf)],
    )
    router.add_api_route(
        "/login/verify",
        make_login_verify(deps),
        methods=["POST"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_csrf)],
    )
    router.add_api_route(
        "/",
        make_home_page(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/logout",
        make_logout_submit(deps),
        methods=["POST"],
        dependencies=[Depends(require_client), Depends(require_csrf)],
    )
    router.add_api_route("/healthz", make_healthz(deps), methods=["GET"])
    return router
