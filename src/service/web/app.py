from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from mailer.resources import static_directory
from mailer.web.security import SecurityHeadersMiddleware
from service.application.types import ServiceDeps
from service.web.account_routes import account_router
from service.web.admin_routes import admin_router
from service.web.admin_ui_routes import admin_ui_router
from service.web.body_limit import ServiceBodyLimitMiddleware
from service.web.identity_routes import identity_router


def create_app(deps: ServiceDeps) -> FastAPI:
    app = FastAPI(
        title="Account and verification service",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.include_router(account_router(deps))
    app.include_router(admin_router(deps))
    app.include_router(admin_ui_router(deps))
    app.include_router(identity_router(deps))
    app.mount("/static", StaticFiles(directory=static_directory()), name="static")

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.add_middleware(ServiceBodyLimitMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        cookie_secure=deps.config.cookie_secure,
        no_store_prefixes=("/admin", "/accounts", "/license"),
    )
    return app
