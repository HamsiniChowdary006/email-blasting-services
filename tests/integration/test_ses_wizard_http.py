import logging
from pathlib import Path

import pytest
from tests.fakes.http_client import HttpClient, RunningServer, csrf_token, login
from tests.fakes.ses_setup import NOT_FOUND, FakeSesSetup, account_snapshot
from tests.fakes.web_env import WebEnvOptions, make_web_env

from mailer.domain.errors import Err, Ok

HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_FORBIDDEN = 403
CANARY_SECRET = "canarysecretphrasenotrealcredential"
ACCESS_KEY = "AKIAEXAMPLE1234567"


def post_step(
    client: HttpClient, page_body: str, action: str, fields: dict[str, str]
) -> str:
    form = {"csrf_token": csrf_token(page_body)}
    form.update(fields)
    saved = client.request("POST", f"/ses-setup/{action}", form)
    assert saved.status == HTTP_REDIRECT
    return saved.headers["Location"]


def test_wizard_requires_login_and_csrf(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        anonymous = client.request("GET", "/ses-setup")
        login(client, env)
        page = client.request("GET", "/ses-setup/1")
        forged = client.request(
            "POST",
            "/ses-setup/region",
            {"csrf_token": "forged-token", "region": "eu-west-1"},
        )

    assert anonymous.status == HTTP_REDIRECT
    assert page.status == HTTP_OK
    assert forged.status == HTTP_FORBIDDEN


def test_wizard_flow_persists_resume_point_and_runs_simulator(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    setup = FakeSesSetup()
    env = make_web_env(tmp_path, WebEnvOptions(ses_setup=setup))
    with RunningServer(env.app) as client:
        login(client, env)
        start = client.request("GET", "/ses-setup")
        assert start.status == HTTP_REDIRECT
        assert start.headers["Location"] == "/ses-setup/1"

        page = client.request("GET", "/ses-setup/1")
        assert "Amazon SES setup" in page.body and "Choose your region" in page.body
        location = post_step(client, page.body, "region", {"region": "ap-south-1"})
        assert location.startswith("/ses-setup/2")

        page = client.request("GET", "/ses-setup/2")
        for expected in (
            "token-one._domainkey.send.example.com",
            "v=spf1 include:amazonses.com ~all",
            "_dmarc.example.com",
            "data-copy",
        ):
            assert expected in page.body
        location = post_step(
            client, page.body, "subdomain", {"sending_subdomain": "send.example.com"}
        )
        assert location.startswith("/ses-setup/3")

        page = client.request("GET", "/ses-setup/3")
        assert "client@example.com" in page.body
        location = post_step(
            client, page.body, "test-inboxes", {"test_inbox": "tester@example.org"}
        )
        assert location.startswith("/ses-setup/4")

        page = client.request("GET", "/ses-setup/4")
        assert "300 messages per day" in page.body
        assert "6,600 messages per month" in page.body
        location = post_step(
            client,
            page.body,
            "production",
            {"website_url": "https://example.com", "production_requested": "1"},
        )
        assert location.startswith("/ses-setup/5")

        page = client.request("GET", "/ses-setup/5")
        for expected in (
            "ses:SendEmail",
            "ses:GetEmailIdentity",
            "YOUR_AWS_ACCOUNT_ID",
        ):
            assert expected in page.body
        with caplog.at_level(logging.DEBUG):
            location = post_step(
                client,
                page.body,
                "credentials",
                {"ses_access_key_id": ACCESS_KEY, "ses_secret": CANARY_SECRET},
            )
            page = client.request("GET", "/ses-setup/6")
        assert location.startswith("/ses-setup/6")
        assert CANARY_SECRET not in page.body and CANARY_SECRET not in caplog.text
        for expected in (
            "success@simulator.amazonses.com",
            "bounce@simulator.amazonses.com",
            "complaint@simulator.amazonses.com",
        ):
            assert expected in page.body
        ran = client.request(
            "POST",
            "/ses-setup/simulator",
            {"csrf_token": csrf_token(page.body)},
        )
        assert ran.status == HTTP_REDIRECT
        page = client.request("GET", "/ses-setup/6")
        assert "Simulator test passed" in page.body

        resume = client.request("GET", "/ses-setup")
        assert resume.headers["Location"] == "/ses-setup/6"

    recipients = [str(message.to) for message in env.gateway.messages]
    assert recipients[-3:] == [
        "success@simulator.amazonses.com",
        "bounce@simulator.amazonses.com",
        "complaint@simulator.amazonses.com",
    ]
    config = env.app_deps.user_config.current()
    assert config is not None
    assert config.ses_region.value == "ap-south-1"
    assert env.app_deps.user_config.secret_stored() is True
    rows = env.database.connection.execute(
        "SELECT detail_json FROM audit_log"
    ).fetchall()
    assert all(CANARY_SECRET not in str(row[0]) for row in rows)


def test_wizard_shows_plain_language_fixes_for_sandbox_and_missing_identity(
    tmp_path: Path,
) -> None:
    setup = FakeSesSetup()
    setup.set_identity("send.example.com", Err(NOT_FOUND))
    setup.account = Ok(
        account_snapshot(production=False, max_24_hour_send=200.0, max_send_rate=1.0)
    )
    env = make_web_env(tmp_path, WebEnvOptions(ses_setup=setup))
    with RunningServer(env.app) as client:
        login(client, env)
        subdomain_page = client.request("GET", "/ses-setup/2")
        production_page = client.request("GET", "/ses-setup/4")

    assert "could not find" in subdomain_page.body
    assert "Create identity" in subdomain_page.body
    assert "sandbox" in production_page.body
    assert "200" in production_page.body
    assert "Request production access" in production_page.body


def test_wizard_validation_errors_rerender_step(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        login(client, env)
        page = client.request("GET", "/ses-setup/3")
        rejected = client.request(
            "POST",
            "/ses-setup/test-inboxes",
            {
                "csrf_token": csrf_token(page.body),
                "test_inbox": "success@simulator.amazonses.com",
            },
        )

    assert rejected.status == HTTP_OK
    assert "real inbox" in rejected.body
