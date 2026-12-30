import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from mailer.application.account_gate import AccountGateService
from mailer.application.admin import AdminDeps
from mailer.application.auth import AuthDeps
from mailer.application.campaigns_types import CampaignDeps
from mailer.application.ses_wizard import SesWizardService
from mailer.application.status import StatusDeps
from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.application.user_config import UserConfigService
from mailer.domain.backup import EncryptedBackup
from mailer.resources import static_directory
from mailer.web import messages
from mailer.web.admin_routes import AdminRedirect, create_admin_router
from mailer.web.auth_routes import (
    HTTP_FORBIDDEN,
    REDIRECT_STATUS,
    LoginRedirect,
    create_auth_router,
)
from mailer.web.campaign_routes import create_campaign_router
from mailer.web.dashboard_routes import create_dashboard_router
from mailer.web.rendering import business_name, render_page
from mailer.web.security import (
    BodyLimitMiddleware,
    LocalHostMiddleware,
    SecurityHeadersMiddleware,
    apply_security_headers,
)
from mailer.web.ses_wizard_routes import create_ses_wizard_router
from mailer.web.settings_routes import create_settings_router
from mailer.web.setup_routes import create_setup_router
from mailer.web.unsubscribe_routes import create_unsubscribe_router

HTTP_NOT_FOUND = 404
HTTP_SERVER_ERROR = 500
REFERENCE_BYTES = 8

logger = logging.getLogger(__name__)


class WorkerHandle(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...


@dataclass(frozen=True)
class AppDeps:
    unsubscribe: UnsubscribeDeps
    auth: AuthDeps
    campaigns: CampaignDeps
    admin: AdminDeps
    status: StatusDeps
    user_config: UserConfigService
    ses_wizard: SesWizardService
    account_gate: AccountGateService
    backup: EncryptedBackup
    cookie_secure: bool
    database_ping: Callable[[], bool]
    worker_heartbeat: Callable[[], datetime | None] | None = None
    worker: WorkerHandle | None = None
    local_only: bool = False


def create_app(deps: AppDeps) -> FastAPI:
    app = FastAPI(
        title=messages.APP_NAME,
        lifespan=make_lifespan(deps),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.include_router(create_auth_router(deps))
    app.include_router(create_setup_router(deps))
    app.include_router(create_dashboard_router(deps))
    app.include_router(create_campaign_router(deps))
    app.include_router(create_settings_router(deps))
    app.include_router(create_ses_wizard_router(deps))
    app.include_router(create_admin_router(deps))
    app.include_router(
        create_unsubscribe_router(
            deps.unsubscribe, lambda: business_name(deps.user_config)
        )
    )
    app.mount(
        "/static",
        StaticFiles(directory=static_directory()),
        name="static",
    )
    app.add_exception_handler(LoginRedirect, login_redirect_handler)
    app.add_exception_handler(AdminRedirect, admin_redirect_handler)
    app.add_exception_handler(StarletteHTTPException, make_http_exception_handler(deps))
    app.add_exception_handler(Exception, make_last_resort_handler(deps))
    app.add_middleware(
        BodyLimitMiddleware, company_name=lambda: business_name(deps.user_config)
    )
    app.add_middleware(SecurityHeadersMiddleware, cookie_secure=deps.cookie_secure)
    if deps.local_only:
        app.add_middleware(LocalHostMiddleware)
    return app


def make_lifespan(
    deps: AppDeps,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if deps.worker is not None:
            deps.worker.start()
        try:
            yield
        finally:
            if deps.worker is not None:
                deps.worker.stop()

    return lifespan


def login_redirect_handler(_request: Request, _exc: Exception) -> Response:
    return RedirectResponse("/login", status_code=REDIRECT_STATUS)


def admin_redirect_handler(_request: Request, _exc: Exception) -> Response:
    return RedirectResponse("/admin/login", status_code=REDIRECT_STATUS)


def make_http_exception_handler(
    deps: AppDeps,
) -> Callable[[Request, Exception], Response]:
    def http_exception_handler(_request: Request, exc: Exception) -> Response:
        status = (
            exc.status_code
            if isinstance(exc, StarletteHTTPException)
            else HTTP_SERVER_ERROR
        )
        return render_error(deps, status, http_error_message(status), "")

    return http_exception_handler


def make_last_resort_handler(
    deps: AppDeps,
) -> Callable[[Request, Exception], Response]:
    def last_resort_handler(_request: Request, exc: Exception) -> Response:
        reference_id = deps.auth.secrets.token_bytes(REFERENCE_BYTES).hex()
        logger.error(
            "Unhandled error (%s) reference %s", type(exc).__name__, reference_id
        )
        response = render_error(
            deps,
            HTTP_SERVER_ERROR,
            messages.ERROR_BODY,
            messages.reference_text(reference_id),
        )
        apply_security_headers(response, deps.cookie_secure)
        return response

    return last_resort_handler


def http_error_message(status: int) -> str:
    if status == HTTP_FORBIDDEN:
        return messages.CSRF_ERROR
    if status == HTTP_NOT_FOUND:
        return messages.NOT_FOUND_BODY
    return messages.ERROR_BODY


def render_error(
    deps: AppDeps, status: int, message: str, reference_text: str
) -> Response:
    context: dict[str, object] = {
        "company_name": business_name(deps.user_config),
        "error_title": messages.ERROR_TITLE,
        "error_message": message,
        "reference_text": reference_text,
        "home_link": messages.HOME_LINK,
    }
    return render_page("error.html", status, context)
