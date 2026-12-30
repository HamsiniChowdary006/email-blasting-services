import re

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mailer.web.security import (
    BODY_METHODS,
    BodyOutcome,
    declared_length,
    drain_body,
    read_limited_body,
    replay_receive,
)

JSON_BODY_LIMIT_BYTES = 64 * 1024
WEBHOOK_BODY_LIMIT_BYTES = 2 * 1024 * 1024
DOCUMENT_BODY_LIMIT_BYTES = 15 * 1024 * 1024
HTTP_TOO_LARGE = 413
WEBHOOK_PATH = "/webhooks/didit"
DOCUMENT_PATH = re.compile(r"^/accounts/\d+/documents$")


def body_limit_for(method: str, path: str) -> int | None:
    if method not in BODY_METHODS:
        return None
    if DOCUMENT_PATH.match(path):
        return DOCUMENT_BODY_LIMIT_BYTES
    if path == WEBHOOK_PATH:
        return WEBHOOK_BODY_LIMIT_BYTES
    return JSON_BODY_LIMIT_BYTES


class ServiceBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        limit = body_limit_for(str(scope.get("method", "")), str(scope["path"]))
        if limit is None:
            await self._app(scope, receive, send)
            return
        declared = declared_length(scope)
        if declared is not None and declared > limit:
            await drain_body(receive, 0)
            await self._send_too_large(scope, receive, send)
            return
        body, outcome, total_read = await read_limited_body(receive, limit)
        if outcome is BodyOutcome.DISCONNECTED:
            return
        if outcome is BodyOutcome.TOO_LARGE:
            await drain_body(receive, total_read)
            await self._send_too_large(scope, receive, send)
            return
        await self._app(scope, replay_receive(body), send)

    async def _send_too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {"error": "body_too_large", "message": "Request body too large."},
            status_code=HTTP_TOO_LARGE,
        )
        await response(scope, receive, send)
