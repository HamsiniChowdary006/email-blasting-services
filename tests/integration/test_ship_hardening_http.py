import re
from pathlib import Path

from tests.fakes.http_client import (
    HttpResponse,
    RunningServer,
    csrf_token,
    login,
)
from tests.fakes.web_env import WebEnvOptions, make_web_env

from mailer.application.campaigns import current_draft
from mailer.web.security import UPLOAD_BODY_LIMIT_BYTES

HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_BAD_REQUEST = 400
HTTP_NOT_FOUND = 404
HTTP_TOO_LARGE = 413
HTTP_SERVER_ERROR = 500
EXPECTED_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)
TEMPLATES_DIRECTORY = Path("src/mailer/web/templates")
STATIC_DIRECTORY = Path("src/mailer/web/static")


def assert_security_headers(response: HttpResponse, hsts: bool) -> None:
    headers = response.headers
    assert headers.get("Content-Security-Policy") == EXPECTED_CSP
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("Referrer-Policy") == "no-referrer"
    assert headers.get("Permissions-Policy") == (
        "camera=(), microphone=(), geolocation=()"
    )
    assert headers.get("Cross-Origin-Opener-Policy") == "same-origin"
    if hsts:
        assert (headers.get("Strict-Transport-Security") or "").startswith("max-age=")
    else:
        assert headers.get("Strict-Transport-Security") is None


def test_headers_on_html_static_healthz_and_not_found(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            login_page = client.request("GET", "/login")
            stylesheet = client.request("GET", "/static/app.css")
            health = client.request("GET", "/healthz")
            missing = client.request("GET", "/no-such-page")
    finally:
        env.database.close()

    assert login_page.status == HTTP_OK
    assert stylesheet.status == HTTP_OK
    assert health.status == HTTP_OK
    assert missing.status == HTTP_NOT_FOUND
    for response in (login_page, stylesheet, health, missing):
        assert_security_headers(response, hsts=True)


def test_hsts_absent_when_cookie_secure_is_false(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(cookie_secure=False))
    try:
        with RunningServer(env.app) as client:
            login_page = client.request("GET", "/login")
    finally:
        env.database.close()

    assert login_page.status == HTTP_OK
    assert_security_headers(login_page, hsts=False)


def test_headers_on_redirect_and_dashboard_fragment(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            redirect = client.request("GET", "/")
            signed_in = login(client, env)
            fragment = client.request("GET", "/dashboard/fragment")
    finally:
        env.database.close()

    assert redirect.status == HTTP_REDIRECT
    assert signed_in.status == HTTP_REDIRECT
    assert fragment.status == HTTP_OK
    assert_security_headers(redirect, hsts=True)
    assert_security_headers(fragment, hsts=True)


def test_headers_on_server_error_page(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)

    def boom() -> str:
        raise RuntimeError("boom")

    env.app.add_api_route("/boom-test", boom, methods=["GET"])
    try:
        with RunningServer(env.app) as client:
            response = client.request("GET", "/boom-test")
    finally:
        env.database.close()

    assert response.status == HTTP_SERVER_ERROR
    assert "Reference:" in response.body
    assert_security_headers(response, hsts=True)


def test_unsubscribe_page_links_stylesheet_and_has_headers(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            response = client.request("GET", "/unsubscribe/not-a-token")
            stylesheet = client.request("GET", "/static/unsubscribe.css")
    finally:
        env.database.close()

    assert response.status == HTTP_BAD_REQUEST
    assert "/static/unsubscribe.css" in response.body
    assert stylesheet.status == HTTP_OK
    assert_security_headers(response, hsts=True)


def test_templates_have_no_inline_style_script_or_handlers() -> None:
    for template in sorted(TEMPLATES_DIRECTORY.glob("*.html")):
        text = template.read_text(encoding="utf-8")
        assert "<style" not in text, template.name
        assert "style=" not in text, template.name
        assert re.search(r"\son\w+=", text) is None, template.name
        for line in text.splitlines():
            if "<script" in line:
                assert "src=" in line, template.name
    assert (STATIC_DIRECTORY / "unsubscribe.css").exists()


SMALL_CSV = (
    "email,first_name,last_name,company,list_type\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
)


def test_oversized_upload_is_rejected_before_parsing(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            login(client, env)
            page = client.request("GET", "/step1")
            response = client.upload(
                "/upload",
                "huge.csv",
                b"x" * (UPLOAD_BODY_LIMIT_BYTES + 1024),
                csrf_token(page.body),
            )
            draft = current_draft(env.campaigns)
    finally:
        env.database.close()

    assert response.status == HTTP_TOO_LARGE
    assert "too large" in response.body
    assert draft is None
    assert_security_headers(response, hsts=True)


def test_normal_upload_is_unaffected_by_the_limit(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            login(client, env)
            page = client.request("GET", "/step1")
            response = client.upload(
                "/upload", "list.csv", SMALL_CSV.encode(), csrf_token(page.body)
            )
    finally:
        env.database.close()

    assert response.status == HTTP_OK
    assert "List checked" in response.body
    assert "1 person will be emailed." in response.body


def test_oversized_form_post_is_rejected(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            page = client.request("GET", "/login")
            response = client.request(
                "POST",
                "/login",
                {"email": "a" * 70000, "csrf_token": csrf_token(page.body)},
            )
    finally:
        env.database.close()

    assert response.status == HTTP_TOO_LARGE
    assert "too large" in response.body
    assert_security_headers(response, hsts=True)
