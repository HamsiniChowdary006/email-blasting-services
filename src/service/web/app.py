from fastapi import FastAPI
from fastapi.responses import JSONResponse

from mailer.web.security import SecurityHeadersMiddleware
from service.application.types import ServiceDeps
from service.web.account_routes import account_router
from service.web.admin_routes import admin_router


def create_app(deps: ServiceDeps, cookie_secure: bool = True) -> FastAPI:
    app = FastAPI(title="Account and verification service", docs_url=None)
    app.include_router(account_router(deps))
    app.include_router(admin_router(deps))

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.add_middleware(SecurityHeadersMiddleware, cookie_secure=cookie_secure)
    return app
