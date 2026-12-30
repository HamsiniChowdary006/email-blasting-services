from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from mailer.domain.errors import Err
from service.application import identity
from service.application.accounts import authenticate_account
from service.application.identity_webhook import handle_didit_webhook
from service.application.types import ServiceDeps
from service.domain.records import AccountId
from service.web import parsing, serializers

EMPTY_FIELDS: frozenset[str] = frozenset()


def identity_router(deps: ServiceDeps) -> APIRouter:
    router = APIRouter()
    register_start(router, deps)
    register_state(router, deps)
    register_webhook(router, deps)
    return router


def register_start(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/identity-check")
    async def start_identity_check(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        body = await parsing.json_body(request, EMPTY_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        account = authenticate_account(
            deps, AccountId(account_id), parsing.bearer_token(request)
        )
        if isinstance(account, Err):
            return parsing.failure_response(account.error)
        result = identity.start_identity_check(deps, account.value.id)
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse(
            {
                "status": "verification_in_progress",
                "start_url": result.value.start_url,
            }
        )


def register_state(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/accounts/{account_id}/verification")
    async def verification_state(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        account = authenticate_account(
            deps, AccountId(account_id), parsing.bearer_token(request)
        )
        if isinstance(account, Err):
            return parsing.failure_response(account.error)
        progress = identity.public_verification_progress(deps, account.value)
        return JSONResponse(serializers.verification_json(progress))


def register_webhook(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/webhooks/didit")
    async def didit_webhook(request: Request) -> JSONResponse:
        raw_body = await request.body()
        headers = {name: value for name, value in request.headers.items()}
        result = handle_didit_webhook(deps, raw_body, headers)
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse({"status": result.value})
