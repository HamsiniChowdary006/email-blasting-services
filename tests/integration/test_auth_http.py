import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import Message
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from threading import Event, Thread
from urllib.error import HTTPError

import uvicorn
from fastapi import FastAPI
from tests.fakes.auth_env import FIRST_CODE, WRONG_CODE
from tests.fakes.web_env import (
    CLIENT_EMAIL,
    WebEnv,
    WebEnvOptions,
    make_web_env,
    suspend,
)

from mailer.application.auth import make_csrf_token
from mailer.domain.records import NewCampaign
from mailer.domain.tokens import make_unsubscribe_token
from mailer.domain.transactional import TransactionalMessage
from mailer.domain.values import EmailAddress
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.web.auth_routes import CSRF_COOKIE, SESSION_COOKIE

HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_FORBIDDEN = 403
HTTP_SERVER_ERROR = 500
SESSION_MAX_AGE = 28800
STARTUP_POLLS = 200


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Message
    body: str

    def set_cookie_headers(self) -> list[str]:
        return self.headers.get_all("Set-Cookie") or []

    def cookie_header(self, name: str) -> str:
        for header in self.set_cookie_headers():
            if header.startswith(f"{name}="):
                return header
        return ""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


class HttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        policy = DefaultCookiePolicy(secure_protocols=("https", "http"))
        self.jar = CookieJar(policy=policy)
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirectHandler()
        )

    def request(
        self, method: str, path: str, data: dict[str, str] | None = None
    ) -> HttpResponse:
        encoded = urllib.parse.urlencode(data).encode() if data is not None else None
        headers = (
            {"Content-Type": "application/x-www-form-urlencoded"}
            if data is not None
            else {}
        )
        request = urllib.request.Request(
            self.base_url + path, data=encoded, method=method, headers=headers
        )
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        body = response.read().decode()
        return HttpResponse(response.status, response.headers, body)

    def cookie_value(self, name: str) -> str:
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value or ""
        return ""


class RunningServer:
    def __init__(self, app: FastAPI) -> None:
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = Thread(target=self.server.run, daemon=True)
        self.client: HttpClient | None = None

    def __enter__(self) -> HttpClient:
        self.thread.start()
        for _ in range(STARTUP_POLLS):
            if self.server.started:
                break
            Event().wait(0.01)
        assert self.server.started
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = HttpClient(f"http://127.0.0.1:{port}")
        return self.client

    def __exit__(self, *_args: object) -> None:
        self.server.should_exit = True
        self.thread.join(5)


def csrf_token(body: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert match is not None
    return match.group(1)


def latest_code(env: WebEnv) -> str:
    message = env.gateway.messages[-1]
    assert isinstance(message, TransactionalMessage)
    match = re.search(r"\b(\d{6})\b", message.text_body)
    assert match is not None
    return match.group(1)


def login(client: HttpClient, env: WebEnv) -> HttpResponse:
    page = client.request("GET", "/login")
    token = csrf_token(page.body)
    client.request("POST", "/login", {"email": CLIENT_EMAIL, "csrf_token": token})
    return client.request(
        "POST",
        "/login/verify",
        {"email": CLIENT_EMAIL, "code": latest_code(env), "csrf_token": token},
    )


def test_full_login_flow_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            page = client.request("GET", "/login")
            csrf_header = page.cookie_header(CSRF_COOKIE)
            token = csrf_token(page.body)
            no_csrf = client.request("POST", "/login", {"email": CLIENT_EMAIL})
            code_page = client.request(
                "POST", "/login", {"email": CLIENT_EMAIL, "csrf_token": token}
            )
            wrong = client.request(
                "POST",
                "/login/verify",
                {"email": CLIENT_EMAIL, "code": WRONG_CODE, "csrf_token": token},
            )
            verified = client.request(
                "POST",
                "/login/verify",
                {
                    "email": CLIENT_EMAIL,
                    "code": latest_code(env),
                    "csrf_token": token,
                },
            )
            session_header = verified.cookie_header(SESSION_COOKIE)
            home = client.request("GET", "/")
            login_again = client.request("GET", "/login")
    finally:
        env.database.close()

    assert page.status == HTTP_OK
    assert "Send me a code" in page.body
    assert "HttpOnly" in csrf_header
    assert "samesite=lax" in csrf_header.lower()
    assert "Secure" in csrf_header
    assert no_csrf.status == HTTP_FORBIDDEN
    assert "This form has expired" in no_csrf.body
    assert code_page.status == HTTP_OK
    assert "If that address is allowed, a code is on its way." in code_page.body
    assert latest_code(env) == FIRST_CODE
    assert "4 tries left." in wrong.body
    assert verified.status == HTTP_REDIRECT
    assert verified.headers.get("Location") == "/"
    assert "HttpOnly" in session_header
    assert "samesite=lax" in session_header.lower()
    assert "Secure" in session_header
    assert "Path=/" in session_header
    assert f"Max-Age={SESSION_MAX_AGE}" in session_header
    assert home.status == HTTP_OK
    assert f"You are signed in as {CLIENT_EMAIL}." in home.body
    assert login_again.status == HTTP_REDIRECT
    assert login_again.headers.get("Location") == "/"


def test_home_redirects_to_login_without_a_session(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            home = client.request("GET", "/")
            code_state = client.request("GET", "/login?code=1")
    finally:
        env.database.close()

    assert home.status == HTTP_REDIRECT
    assert home.headers.get("Location") == "/login"
    assert code_state.status == HTTP_OK
    assert 'name="code"' in code_state.body


def test_logout_requires_csrf_and_clears_the_session(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            verified = login(client, env)
            no_csrf = client.request("POST", "/logout", {})
            still_home = client.request("GET", "/")
            token = csrf_token(still_home.body)
            logged_out = client.request("POST", "/logout", {"csrf_token": token})
            home_after = client.request("GET", "/")
    finally:
        env.database.close()

    assert verified.status == HTTP_REDIRECT
    assert no_csrf.status == HTTP_FORBIDDEN
    assert still_home.status == HTTP_OK
    assert logged_out.status == HTTP_REDIRECT
    assert logged_out.headers.get("Location") == "/login"
    assert home_after.status == HTTP_REDIRECT
    assert home_after.headers.get("Location") == "/login"


def test_lockout_message_after_too_many_wrong_codes(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            page = client.request("GET", "/login")
            token = csrf_token(page.body)
            client.request(
                "POST", "/login", {"email": CLIENT_EMAIL, "csrf_token": token}
            )
            last = None
            for _ in range(5):
                last = client.request(
                    "POST",
                    "/login/verify",
                    {
                        "email": CLIENT_EMAIL,
                        "code": WRONG_CODE,
                        "csrf_token": token,
                    },
                )
    finally:
        env.database.close()

    assert last is not None
    assert "Too many tries. Try again in 15 minutes." in last.body


def test_suspended_account_blocks_login_and_existing_session(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            login(client, env)
            home = client.request("GET", "/")
            suspend(env)
            home_after = client.request("GET", "/")
            login_page = client.request("GET", "/login")
            token = make_csrf_token(env.auth, client.cookie_value(CSRF_COOKIE))
            messages_before = len(env.gateway.messages)
            submit = client.request(
                "POST",
                "/login",
                {"email": CLIENT_EMAIL, "csrf_token": token},
            )
    finally:
        env.database.close()

    assert home.status == HTTP_OK
    assert home_after.status == HTTP_REDIRECT
    assert home_after.headers.get("Location") == "/login"
    assert (
        "This account is currently unavailable. Contact your developer."
        in login_page.body
    )
    assert "Send me a code" not in login_page.body
    assert submit.status == HTTP_OK
    assert (
        "This account is currently unavailable. Contact your developer." in submit.body
    )
    assert len(env.gateway.messages) == messages_before


def test_healthz_reports_database_worker_and_license(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            healthy = client.request("GET", "/healthz")
            suspend(env)
            suspended = client.request("GET", "/healthz")
    finally:
        env.database.close()

    healthy_payload = json.loads(healthy.body)
    suspended_payload = json.loads(suspended.body)
    assert healthy.status == HTTP_OK
    assert healthy_payload["database"] == "ok"
    assert healthy_payload["worker_heartbeat_age_seconds"] == 0.0
    assert healthy_payload["license"] == "active"
    assert healthy_payload["status"] == "ok"
    assert suspended_payload["license"] == "suspended"
    assert suspended_payload["status"] == "degraded"


def test_healthz_reports_database_failure_as_degraded(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(database_ok=False))
    try:
        with RunningServer(env.app) as client:
            response = client.request("GET", "/healthz")
    finally:
        env.database.close()

    payload = json.loads(response.body)
    assert payload["database"] == "error"
    assert payload["status"] == "degraded"


def test_unhandled_error_shows_a_reference_without_leaking_detail(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path)

    def boom() -> dict[str, str]:
        raise RuntimeError("sensitive-detail-123")

    env.app.add_api_route("/boom", boom, methods=["GET"])
    try:
        with RunningServer(env.app) as client:
            response = client.request("GET", "/boom")
    finally:
        env.database.close()

    assert response.status == HTTP_SERVER_ERROR
    assert "Reference:" in response.body
    assert "sensitive-detail-123" not in response.body
    assert "We could not finish that." in response.body


def test_static_css_and_unsubscribe_routes_work_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        campaigns = SqliteCampaignRepository(env.database)
        campaign_id = campaigns.create(
            NewCampaign("December", "claims.csv", "Subject", "Body", env.clock.now())
        )
        token = make_unsubscribe_token(
            EmailAddress("jane@example.com"),
            campaign_id,
            env.settings.unsubscribe_secret.encode(),
        )
        with RunningServer(env.app) as client:
            css = client.request("GET", "/static/app.css")
            confirm = client.request("GET", f"/unsubscribe/{token}")
            done = client.request("POST", f"/unsubscribe/{token}", {})
    finally:
        env.database.close()

    assert css.status == HTTP_OK
    assert "--background" in css.body
    assert confirm.status == HTTP_OK
    assert "j***@example.com" in confirm.body
    assert done.status == HTTP_OK
    assert "You've been unsubscribed" in done.body
