from fastapi import FastAPI

from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.web.unsubscribe_routes import create_unsubscribe_router


def create_app(deps: UnsubscribeDeps, company_name: str) -> FastAPI:
    app = FastAPI(title="Claims Mailer")
    app.include_router(create_unsubscribe_router(deps, company_name))
    return app
