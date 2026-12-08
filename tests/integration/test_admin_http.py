from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.fakes.http_client import HttpClient, RunningServer, csrf_token, login
from tests.fakes.web_env import ADMIN_PASSWORD, make_web_env
from tests.integration.test_client_flow_http import (
    SECOND_CSV,
    marketing_deliveries,
    save_template,
    schedule,
    upload,
)

from mailer.application.campaigns import current_draft
from mailer.application.sending import tick
from mailer.domain.records import LicenseStatus
from mailer.domain.states import RecipientStatus
from mailer.web.page_context import ADMIN_SESSION_COOKIE

HTTP_OK = 200
HTTP_REDIRECT = 303


def admin_login(client: HttpClient, password: str) -> tuple[int, str, str]:
    page = client.request("GET", "/admin/login")
    response = client.request(
        "POST",
        "/admin/login",
        {"password": password, "csrf_token": csrf_token(page.body)},
    )
    return response.status, response.body, response.headers.get("Location") or ""


def test_admin_lockout_then_successful_login_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            status, body, _ = admin_login(client, "wrong-password")
            assert status == HTTP_OK
            assert "That password didn" in body
            for _ in range(3):
                admin_login(client, "wrong-password")
            status, body, _ = admin_login(client, "wrong-password")
            assert status == HTTP_OK
            assert "Too many tries." in body
            status, body, _ = admin_login(client, ADMIN_PASSWORD)
            assert status == HTTP_OK
            assert "Too many tries." in body

            env.clock.value = env.clock.now() + timedelta(minutes=16)
            status, _, location = admin_login(client, ADMIN_PASSWORD)
            assert status == HTTP_REDIRECT
            assert location == "/admin"
            assert client.cookie_value(ADMIN_SESSION_COOKIE)

            home = client.request("GET", "/admin")
            assert home.status == HTTP_OK
            assert "Developer admin" in home.body
            assert "Active" in home.body
            assert "admin_login" in home.body
    finally:
        env.database.close()


def test_admin_pages_require_an_admin_session(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            home = client.request("GET", "/admin")
            assert home.status == HTTP_REDIRECT
            assert home.headers.get("Location") == "/admin/login"
            assert login(client, env).status == HTTP_REDIRECT
            home = client.request("GET", "/admin")
            assert home.status == HTTP_REDIRECT
            assert home.headers.get("Location") == "/admin/login"
    finally:
        env.database.close()


def test_suspension_mid_campaign_stops_sends_within_one_tick(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            assert login(client, env).status == HTTP_REDIRECT
            assert save_template(client, "Hi {{first_name}}.") == HTTP_REDIRECT
            upload(client, "list.csv", SECOND_CSV)
            draft = current_draft(env.campaigns)
            assert draft is not None
            campaign_id = draft.id
            schedule(client, campaign_id)
            env.clock.value = datetime(2026, 12, 8, 17, 59, tzinfo=UTC)
            env.campaigns.recipients.reschedule(
                [
                    (
                        recipient.id,
                        datetime(2026, 12, 8, 17, 58, tzinfo=UTC),
                    )
                    for recipient in env.campaigns.recipients.list_for_campaign(
                        campaign_id
                    )
                ]
            )
            before = marketing_deliveries(env)

            status, _, _ = admin_login(client, ADMIN_PASSWORD)
            assert status == HTTP_REDIRECT
            admin_home = client.request("GET", "/admin")
            confirm = client.request(
                "POST",
                "/admin/suspend/confirm",
                {"reason": "unpaid", "csrf_token": csrf_token(admin_home.body)},
            )
            assert confirm.status == HTTP_OK
            assert "Suspend client access?" in confirm.body
            suspended = client.request(
                "POST",
                "/admin/suspend",
                {"reason": "unpaid", "csrf_token": csrf_token(confirm.body)},
            )
            assert suspended.status == HTTP_REDIRECT
            assert suspended.headers.get("Location") == "/admin?notice=suspended"

            report = tick(env.sending)
            assert report.idle_reason == "license_suspended"
            assert marketing_deliveries(env) == before
            counts = env.campaigns.recipients.count_by_status(campaign_id)
            assert counts.get(RecipientStatus.SENT, 0) == 0
            assert env.app_state.get().license_status is LicenseStatus.SUSPENDED

            client_home = client.request("GET", "/")
            assert client_home.status == HTTP_REDIRECT
            assert client_home.headers.get("Location") == "/login"

            admin_home = client.request("GET", "/admin")
            assert "Suspended" in admin_home.body
            restore_confirm = client.request(
                "POST",
                "/admin/restore/confirm",
                {"csrf_token": csrf_token(admin_home.body)},
            )
            assert restore_confirm.status == HTTP_OK
            restored = client.request(
                "POST",
                "/admin/restore",
                {"csrf_token": csrf_token(restore_confirm.body)},
            )
            assert restored.status == HTTP_REDIRECT
            assert login(client, env).status == HTTP_REDIRECT
            home = client.request("GET", "/")
            assert home.status == HTTP_OK
    finally:
        env.database.close()
