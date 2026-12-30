import re
import urllib.parse
from datetime import timedelta
from pathlib import Path

from tests.fakes.desktop_e2e import (
    CSV_TEXT,
    DOCUMENT_KINDS,
    HTTP_OK,
    HTTP_REDIRECT,
    admin_headers,
    approve_with_domain_proof,
    domain_proof_from,
    import_and_schedule,
    make_desktop,
    marketing,
    relogin,
    run_ses_wizard,
    save_settings,
    save_template,
    signup,
    tick_until_sent,
    upload_document,
    verify_code,
)
from tests.fakes.http_client import HttpClient, RunningServer, csrf_token
from tests.fakes.service_env import (
    JsonClient,
    issue_activation_notice,
    make_service_env,
    running_client,
    sign_checklist,
)
from tests.fakes.system import FakeClock

from mailer.application.sending import tick
from mailer.desktop import DesktopOptions, DesktopPaths, NullWindowOpener, start_desktop
from service.infra.adapters import FakeDomainIntel

TWO = 2


def test_clean_install_signup_to_campaign_and_unsubscribe(tmp_path: Path) -> None:
    service = make_service_env(tmp_path / "service")
    clock = FakeClock(service.clock.now())
    with running_client(service) as service_http:
        desktop = make_desktop(tmp_path, service_http.base_url, clock)
        with RunningServer(desktop.runtime.app) as client:
            body = signup(client, "asha@acme.example.com", "acme.example.com", "Acme")
            body = verify_code(client, body, service.mailer.sent[-1].code)
            approve_with_domain_proof(client, service, body)
            health = client.request("GET", "/healthz")
            assert '"license":"active"' in health.body
            save_settings(client, "acme.example.com", "Acme")
            run_ses_wizard(client, "acme.example.com", "asha@acme.example.com")
            simulator = [str(message.to) for message in desktop.gateway.messages]
            assert simulator[-3:] == [
                "success@simulator.amazonses.com",
                "bounce@simulator.amazonses.com",
                "complaint@simulator.amazonses.com",
            ]
            status, blocked = save_template(
                client, "Your SBI account is blocked", "Verify your OTP now."
            )
            assert status == HTTP_OK and "impersonates" in blocked
            status, _ = save_template(
                client, "Hello {{first_name}}", "Hi {{first_name}}, your invoice."
            )
            assert status == HTTP_REDIRECT
            import_and_schedule(client, desktop, CSV_TEXT)
            assert tick_until_sent(desktop, TWO) == TWO
            delivered = marketing(desktop)
            assert {message.to.value for message in delivered} == {
                "jane@example.com",
                "bob@example.com",
            }
            assert all("Unsubscribe" in message.text_body for message in delivered)
            link = re.search(r"https://\S+/unsubscribe/\S+", delivered[0].text_body)
            assert link is not None
            path = urllib.parse.urlparse(link.group(0)).path
            confirm = client.request("GET", path)
            assert confirm.status == HTTP_OK
            done = client.request("POST", path, {})
            assert done.status == HTTP_OK
            relogin(client, service, "asha@acme.example.com")
            import_and_schedule(
                client,
                desktop,
                "email,first_name,last_name,company,list_type\n"
                f"{delivered[0].to.value},Jane,Doe,Acme,cold\n"
                "gina@example.com,Gina,Hall,Acme,cold\n",
            )
            assert tick_until_sent(desktop, 1) == 1
            assert marketing(desktop)[-1].to.value == "gina@example.com"
        desktop.database.close()
    service.database.close()


def test_grey_zone_documents_admin_approve_then_license(tmp_path: Path) -> None:
    service = make_service_env(
        tmp_path / "service", FakeDomainIntel(age_days=10, website_live=False)
    )
    clock = FakeClock(service.clock.now())
    with running_client(service) as service_http:
        desktop = make_desktop(tmp_path, service_http.base_url, clock)
        with RunningServer(desktop.runtime.app) as client:
            body = signup(client, "asha@gmail.com", "newshop.example.com", "New Shop")
            body = verify_code(client, body, service.mailer.sent[-1].code)
            txt_name, txt_value = domain_proof_from(body)
            service.dns.add(txt_name, txt_value)
            checked = client.request(
                "POST", "/setup/check", {"csrf_token": csrf_token(body)}
            )
            body = checked.body
            assert "Verification in progress" in body
            assert "Government ID" in body
            health = client.request("GET", "/healthz")
            assert '"license":"active"' not in health.body
            for kind in DOCUMENT_KINDS:
                page = client.request("GET", "/setup")
                upload_document(client, page.body, kind)
            admin = JsonClient(service_http.base_url)
            headers = admin_headers(admin)
            queue = admin.request("GET", "/admin/review-queue", None, headers)
            assert queue.status == HTTP_OK
            accounts = queue.body["queue"]
            assert isinstance(accounts, list) and len(accounts) == 1
            account_id = accounts[0]["account_id"]
            sign_checklist(service, int(account_id))
            approved = admin.request(
                "POST",
                f"/admin/accounts/{account_id}/review",
                {"decision": "approve", "note": "documents checked"},
                headers,
            )
            assert approved.status == HTTP_OK, approved.body
            issue_activation_notice(service, int(account_id))
            page = client.request("GET", "/setup")
            checked = client.request(
                "POST", "/setup/check", {"csrf_token": csrf_token(page.body)}
            )
            assert "approved and licensed" in checked.body
            health = client.request("GET", "/healthz")
            assert '"license":"active"' in health.body
        desktop.database.close()
    service.database.close()


def test_suspension_stops_sending_within_48_hours(tmp_path: Path) -> None:
    service = make_service_env(tmp_path / "service")
    clock = FakeClock(service.clock.now())
    with running_client(service) as service_http:
        desktop = make_desktop(tmp_path, service_http.base_url, clock)
        with RunningServer(desktop.runtime.app) as client:
            body = signup(client, "asha@acme.example.com", "acme.example.com", "Acme")
            body = verify_code(client, body, service.mailer.sent[-1].code)
            approve_with_domain_proof(client, service, body)
            save_settings(client, "acme.example.com", "Acme")
            status, _ = save_template(client, "Hello", "Hi {{first_name}}.")
            assert status == HTTP_REDIRECT
            import_and_schedule(client, desktop, CSV_TEXT)
            assert tick_until_sent(desktop, TWO) == TWO
            relogin(client, service, "asha@acme.example.com")
            import_and_schedule(
                client,
                desktop,
                "email,first_name,last_name,company,list_type\n"
                "gina@example.com,Gina,Hall,Acme,cold\n",
            )
            admin = JsonClient(service_http.base_url)
            headers = admin_headers(admin)
            account_id = 1
            suspended = admin.request(
                "POST",
                f"/admin/accounts/{account_id}/suspend",
                {"note": "abuse report"},
                headers,
            )
            assert suspended.status == HTTP_OK, suspended.body
            clock.value += timedelta(hours=47)
            service.clock.value += timedelta(hours=47)
            report = tick(desktop.runtime.sending_deps)
            assert report.sent == 0
            assert report.idle_reason == "license_suspended"
            assert len(marketing(desktop)) == TWO
        desktop.database.close()
    service.database.close()


def test_desktop_launcher_fresh_app_data(tmp_path: Path) -> None:
    service = make_service_env(tmp_path / "service")
    with running_client(service) as service_http:
        paths = DesktopPaths.under(tmp_path / "fresh-app-data")
        handle = start_desktop(
            paths,
            NullWindowOpener(),
            DesktopOptions(gateway="fake", account_service_url=service_http.base_url),
        )
        try:
            client = HttpClient(handle.url)
            health = client.request("GET", "/healthz")
            assert health.status == HTTP_OK
            setup = client.request("GET", "/setup")
            assert setup.status == HTTP_OK
            assert "Create an account" in setup.body
            assert paths.database.exists()
            assert paths.runtime_file.exists()
        finally:
            handle.stop()
    service.database.close()
