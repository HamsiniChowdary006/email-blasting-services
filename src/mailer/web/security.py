from enum import Enum
from typing import Callable
from urllib.parse import urlsplit

from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mailer.web import messages
from mailer.web.rendering import render_page

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)
HSTS_VALUE = "max-age=31536000; includeSubDomains"
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=()"
HTTP_TOO_LARGE = 413
UPLOAD_BODY_LIMIT_BYTES = 5 * 1024 * 1024
DOCUMENT_BODY_LIMIT_BYTES = 11 * 1024 * 1024
FORM_BODY_LIMIT_BYTES = 64 * 1024
UPLOAD_PATH = "/upload"
DOCUMENT_UPLOAD_PATH = "/setup/document"
BACKUP_RESTORE_PATH = "/settings/backup/restore"
BACKUP_BODY_LIMIT_BYTES = 16 * 1024 * 1024
BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
DRAIN_LIMIT_BYTES = 64 * 1024 * 1024


def security_headers(cookie_secure: bool) -> tuple[tuple[str, str], ...]:
    headers = (
        ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
        ("Permissions-Policy", PERMISSIONS_POLICY),
        ("Cross-Origin-Opener-Policy", "same-origin"),
    )
    if cookie_secure:
        return (*headers, ("Strict-Transport-Security", HSTS_VALUE))
    return headers


def apply_security_headers(response: Response, cookie_secure: bool) -> None:
    for name, value in security_headers(cookie_secure):
        response.headers[name] = value


class SecurityHeadersMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        cookie_secure: bool,
        no_store_prefixes: tuple[str, ...] = (),
    ) -> None:
        self._app = app
        self._headers = tuple(
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in security_headers(cookie_secure)
        )
        self._no_store_prefixes = no_store_prefixes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = str(scope.get("path", ""))
        no_store = (
            path.startswith(self._no_store_prefixes)
            if self._no_store_prefixes
            else False
        )

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                headers.extend(self._headers)
                if no_store and not any(
                    name.lower() == b"cache-control" for name, _value in headers
                ):
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, send_with_headers)


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
HTTP_FORBIDDEN = 403


def local_host_allowed(host_header: str) -> bool:
    host = host_header.strip().lower()
    if host.startswith("["):
        return False
    name = host.rpartition(":")[0] if ":" in host else host
    return name in LOCAL_HOSTS


def local_origin_allowed(origin: str) -> bool:
    if not origin:
        return True
    parsed = urlsplit(origin)
    return parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS


class LocalHostMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = {
            name.lower().decode("latin-1"): value.decode("latin-1")
            for name, value in scope.get("headers", [])
        }
        method = str(scope.get("method", ""))
        origin_ok = method not in BODY_METHODS or local_origin_allowed(
            headers.get("origin", "")
        )
        if not local_host_allowed(headers.get("host", "")) or not origin_ok:
            response = Response("Forbidden", status_code=HTTP_FORBIDDEN)
            await response(scope, receive, send)
            return
        await self._app(scope, receive, send)


def body_limit_for(method: str, path: str) -> int | None:
    if method not in BODY_METHODS:
        return None
    if path == BACKUP_RESTORE_PATH:
        return BACKUP_BODY_LIMIT_BYTES
    if path == DOCUMENT_UPLOAD_PATH:
        return DOCUMENT_BODY_LIMIT_BYTES
    if path == UPLOAD_PATH:
        return UPLOAD_BODY_LIMIT_BYTES
    return FORM_BODY_LIMIT_BYTES


def declared_length(scope: Scope) -> int | None:
    headers: list[tuple[bytes, bytes]] = list(scope.get("headers", []))
    for name, value in headers:
        if name.lower() == b"content-length":
            return parse_length(value)
    return None


def parse_length(value: bytes) -> int | None:
    try:
        length = int(value.decode("latin-1").strip())
    except ValueError:
        return None
    return length if length >= 0 else None


class BodyOutcome(Enum):
    ACCEPTED = "accepted"
    TOO_LARGE = "too_large"
    DISCONNECTED = "disconnected"


async def read_limited_body(
    receive: Receive, limit: int
) -> tuple[bytes, BodyOutcome, int]:
    chunks: list[bytes] = []
    total = 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return b"", BodyOutcome.DISCONNECTED, total
        chunk = bytes(message.get("body", b""))
        total += len(chunk)
        if total > limit:
            return b"", BodyOutcome.TOO_LARGE, total
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks), BodyOutcome.ACCEPTED, total


async def drain_body(receive: Receive, already_read: int) -> None:
    total = already_read
    while total <= DRAIN_LIMIT_BYTES:
        message = await receive()
        if message["type"] == "http.disconnect":
            return
        total += len(bytes(message.get("body", b"")))
        if not message.get("more_body", False):
            return


def replay_receive(body: bytes) -> Receive:
    delivered = False

    async def receive() -> Message:
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive


async def disconnected_receive() -> Message:
    return {"type": "http.disconnect"}


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, company_name: Callable[[], str]) -> None:
        self._app = app
        self._company_name = company_name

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
            await self._send_too_large(scope, send)
            return
        body, outcome, total_read = await read_limited_body(receive, limit)
        if outcome is BodyOutcome.DISCONNECTED:
            return
        if outcome is BodyOutcome.TOO_LARGE:
            await drain_body(receive, total_read)
            await self._send_too_large(scope, send)
            return
        await self._app(scope, replay_receive(body), send)

    async def _send_too_large(self, scope: Scope, send: Send) -> None:
        context: dict[str, object] = {
            "company_name": self._company_name(),
            "error_title": messages.ERROR_TITLE,
            "error_message": messages.TOO_LARGE_BODY,
            "reference_text": "",
            "home_link": messages.HOME_LINK,
        }
        response = render_page("error.html", HTTP_TOO_LARGE, context)
        await response(scope, disconnected_receive, send)
