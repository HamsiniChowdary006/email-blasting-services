import logging
from pathlib import Path

import pytest
from tests.fakes.http_client import RunningServer, csrf_token, login
from tests.fakes.web_env import make_web_env

CANARY_SECRET = "canarysecretphrasenotrealcredential"
ACCESS_KEY = "AKIAIOSFODNN7EXAMPLE"
HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_FORBIDDEN = 403
SAVED_CAP = 125
SEEDED_CAP = 300


def settings_form(token: str, **overrides: str) -> dict[str, str]:
    form = {
        "csrf_token": token,
        "business_name": "Acme Widgets",
        "business_domain": "acme.example.org",
        "from_name": "Acme Team",
        "from_address": "hello@send.acme.example.org",
        "reply_to_address": "support@acme.example.org",
        "postal_address": "42 Widget Way, Austin, TX 78701",
        "daily_cap": "125",
        "ses_region": "ap-south-1",
        "ses_access_key_id": ACCESS_KEY,
        "ses_secret": CANARY_SECRET,
    }
    form.update(overrides)
    return form


def test_settings_page_shows_seeded_config_and_saves_changes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        login(client, env)
        page = client.request("GET", "/settings")
        assert page.status == HTTP_OK
        assert "Claims Co" in page.body
        assert "sender@send.example.com" in page.body
        assert CANARY_SECRET not in page.body

        with caplog.at_level(logging.DEBUG):
            saved = client.request(
                "POST", "/settings", settings_form(csrf_token(page.body))
            )
            after = client.request("GET", "/settings")
            status = client.request("GET", "/status")
            step1 = client.request("GET", "/step1")

    assert saved.status == HTTP_REDIRECT
    assert "Acme Widgets" in after.body
    assert "125" in after.body
    assert "ap-south-1" in after.body
    assert "42 Widget Way" in step1.body
    current = env.app_deps.user_config.current()
    assert current is not None
    assert current.business_name == "Acme Widgets"
    assert current.daily_cap.value == SAVED_CAP
    assert env.app_deps.user_config.secret_stored() is True
    assert CANARY_SECRET not in after.body
    assert CANARY_SECRET not in status.body
    assert CANARY_SECRET not in caplog.text
    rows = env.database.connection.execute(
        "SELECT detail_json FROM audit_log"
    ).fetchall()
    assert rows
    assert all(CANARY_SECRET not in str(row[0]) for row in rows)
    assert all(ACCESS_KEY not in str(row[0]) for row in rows)


def test_settings_validation_errors_keep_previous_config(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        login(client, env)
        page = client.request("GET", "/settings")
        rejected = client.request(
            "POST",
            "/settings",
            settings_form(
                csrf_token(page.body),
                daily_cap="501",
                from_address="hello@other.example.net",
                ses_secret="correct horse battery staple extra",
            ),
        )

    assert rejected.status == HTTP_OK
    assert "300" in rejected.body
    current = env.app_deps.user_config.current()
    assert current is not None
    assert current.business_name == "Claims Co"
    assert current.daily_cap.value == SEEDED_CAP


def test_settings_requires_login_and_csrf(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        anonymous = client.request("GET", "/settings")
        login(client, env)
        page = client.request("GET", "/settings")
        forged = client.request("POST", "/settings", settings_form("forged-token"))
        assert page.status == HTTP_OK

    assert anonymous.status == HTTP_REDIRECT
    assert forged.status == HTTP_FORBIDDEN
    current = env.app_deps.user_config.current()
    assert current is not None
    assert current.business_name == "Claims Co"
