import asyncio

from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from mailer.web.security import (
    DOCUMENT_BODY_LIMIT_BYTES,
    FORM_BODY_LIMIT_BYTES,
    UPLOAD_BODY_LIMIT_BYTES,
    BodyLimitMiddleware,
    SecurityHeadersMiddleware,
    apply_security_headers,
    body_limit_for,
    security_headers,
)

EXPECTED_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)
HTTP_OK = 200
HTTP_TOO_LARGE = 413


def test_security_headers_cover_csp_and_framing() -> None:
    headers = dict(security_headers(cookie_secure=False))

    assert headers["Content-Security-Policy"] == EXPECTED_CSP
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Permissions-Policy"] == ("camera=(), microphone=(), geolocation=()")
    assert headers["Cross-Origin-Opener-Policy"] == "same-origin"


def test_hsts_is_sent_only_when_cookies_are_secure() -> None:
    insecure = dict(security_headers(cookie_secure=False))
    secure = dict(security_headers(cookie_secure=True))

    assert "Strict-Transport-Security" not in insecure
    assert secure["Strict-Transport-Security"].startswith("max-age=")


def test_apply_security_headers_sets_response_headers() -> None:
    response = Response("ok")

    apply_security_headers(response, cookie_secure=True)

    assert response.headers["content-security-policy"] == EXPECTED_CSP
    assert response.headers["strict-transport-security"].startswith("max-age=")


async def ok_app(_scope: Scope, _receive: Receive, send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": HTTP_OK,
            "headers": [(b"content-type", b"text/plain")],
        }
    )
    await send({"type": "http.response.body", "body": b"ok"})


def run_middleware(cookie_secure: bool) -> list[Message]:
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    middleware = SecurityHeadersMiddleware(ok_app, cookie_secure=cookie_secure)
    scope: Scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    asyncio.run(middleware(scope, receive, send))
    return sent


def start_headers(messages: list[Message]) -> dict[str, str]:
    start = messages[0]
    raw = start["headers"]
    return {name.decode(): value.decode() for name, value in raw}


def test_middleware_adds_headers_to_response_start() -> None:
    headers = start_headers(run_middleware(cookie_secure=False))

    assert headers["content-type"] == "text/plain"
    assert headers["content-security-policy"] == EXPECTED_CSP
    assert headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in headers


def test_middleware_adds_hsts_when_cookie_secure() -> None:
    headers = start_headers(run_middleware(cookie_secure=True))

    assert headers["strict-transport-security"].startswith("max-age=")


def test_middleware_passes_non_http_scopes_through() -> None:
    seen: list[str] = []

    async def lifespan_app(scope: Scope, _receive: Receive, send: Send) -> None:
        seen.append(str(scope["type"]))
        await send({"type": "lifespan.startup.complete"})

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(_message: Message) -> None:
        return None

    middleware = SecurityHeadersMiddleware(lifespan_app, cookie_secure=False)
    asyncio.run(middleware({"type": "lifespan"}, receive, send))

    assert seen == ["lifespan"]


def test_body_limits_by_method_and_path() -> None:
    assert body_limit_for("POST", "/upload") == UPLOAD_BODY_LIMIT_BYTES
    assert body_limit_for("POST", "/setup/document") == DOCUMENT_BODY_LIMIT_BYTES
    assert DOCUMENT_BODY_LIMIT_BYTES == 11 * 1024 * 1024
    assert body_limit_for("POST", "/login") == FORM_BODY_LIMIT_BYTES
    assert body_limit_for("PUT", "/template") == FORM_BODY_LIMIT_BYTES
    assert body_limit_for("POST", "/upload/extra") == FORM_BODY_LIMIT_BYTES
    assert body_limit_for("GET", "/upload") is None
    assert body_limit_for("DELETE", "/campaigns/1") is None
    assert UPLOAD_BODY_LIMIT_BYTES == 5 * 1024 * 1024
    assert FORM_BODY_LIMIT_BYTES == 64 * 1024


class EchoApp:
    def __init__(self) -> None:
        self.received = b""
        self.called = False

    async def __call__(self, _scope: Scope, receive: Receive, send: Send) -> None:
        self.called = True
        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                break
            chunks.append(bytes(message.get("body", b"")))
            if not message.get("more_body", False):
                break
        self.received = b"".join(chunks)
        await send(
            {
                "type": "http.response.start",
                "status": HTTP_OK,
                "headers": [(b"content-type", b"text/plain")],
            }
        )
        await send({"type": "http.response.body", "body": b"echo"})


def run_body_limit(
    chunks: list[bytes], headers: list[tuple[bytes, bytes]], path: str = "/login"
) -> tuple[EchoApp, list[Message]]:
    app = EchoApp()
    sent: list[Message] = []
    remaining = list(chunks)

    async def receive() -> Message:
        if remaining:
            chunk = remaining.pop(0)
            return {
                "type": "http.request",
                "body": chunk,
                "more_body": bool(remaining),
            }
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    middleware = BodyLimitMiddleware(app, company_name=lambda: "Claims Co")
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": headers,
    }
    asyncio.run(middleware(scope, receive, send))
    return app, sent


def sent_status(messages: list[Message]) -> int:
    status = messages[0]["status"]
    assert isinstance(status, int)
    return status


def test_body_under_limit_reaches_the_app_intact() -> None:
    app, sent = run_body_limit([b"email=a", b"@example.com"], [])

    assert app.called
    assert app.received == b"email=a@example.com"
    assert sent_status(sent) == HTTP_OK


def test_streamed_body_over_limit_is_rejected() -> None:
    chunks = [b"x" * 40000, b"x" * 40000]
    app, sent = run_body_limit(chunks, [])

    assert not app.called
    assert sent_status(sent) == HTTP_TOO_LARGE
    body = b"".join(bytes(message.get("body", b"")) for message in sent)
    assert b"too large" in body


def test_declared_length_over_limit_is_rejected_without_reading() -> None:
    headers = [(b"content-length", str(FORM_BODY_LIMIT_BYTES + 1).encode())]
    app, sent = run_body_limit([b"x"], headers)

    assert not app.called
    assert sent_status(sent) == HTTP_TOO_LARGE


def test_upload_path_allows_larger_bodies_than_forms() -> None:
    chunks = [b"x" * (FORM_BODY_LIMIT_BYTES + 1)]
    app, sent = run_body_limit(chunks, [], path="/upload")

    assert app.called
    assert sent_status(sent) == HTTP_OK
