import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from tools.driver.rng import DriverRng

from mailer.application.sending import tick
from mailer.bootstrap import (
    AppRuntime,
    RuntimeAdapters,
    build_app_runtime,
    open_database,
)
from mailer.desktop import (
    DesktopOptions,
    DesktopPaths,
    desktop_settings,
    ensure_unsubscribe_secret,
)
from mailer.domain.errors import Ok
from mailer.domain.rendering import RenderedMessage
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.mail.fake_gateway import FakeMailGateway
from service.application import review as service_review
from tests.fakes.http_client import HttpClient, csrf_token
from tests.fakes.service_env import (
    ADMIN_TOKEN,
    JsonClient,
    ServiceEnv,
    issue_activation_notice,
    sign_checklist,
)
from tests.fakes.system import FakeClock

HTTP_OK = 200
HTTP_REDIRECT = 303
CSV_TEXT = (
    "email,first_name,last_name,company,list_type\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
    "bob@example.com,Bob,Smith,Acme,cold\n"
)
DOCUMENT_KINDS = (
    "government_id",
    "business_registration",
    "authorisation_proof",
)


@dataclass
class DesktopEnv:
    runtime: AppRuntime
    database: Database
    gateway: FakeMailGateway
    clock: FakeClock
    paths: DesktopPaths


def make_desktop(tmp_path: Path, service_url: str, clock: FakeClock) -> DesktopEnv:
    paths = DesktopPaths.under(tmp_path / "app-data")
    paths.root.mkdir(parents=True)
    paths.backups.mkdir(parents=True)
    settings = desktop_settings(
        paths,
        ensure_unsubscribe_secret(paths, DesktopOptions(gateway="fake")),
        "fake",
        service_url,
    )
    database = open_database(settings, clock)
    gateway = FakeMailGateway()
    runtime = build_app_runtime(
        settings,
        database,
        RuntimeAdapters(gateway=gateway, clock=clock, rng=DriverRng(20261216)),
        worker_enabled=False,
    )
    return DesktopEnv(runtime, database, gateway, clock, paths)


def signup(client: HttpClient, email: str, domain: str, business: str) -> str:
    page = client.request("GET", "/setup")
    assert page.status == HTTP_OK
    assert "Create an account" in page.body
    signed_up = client.request(
        "POST",
        "/setup/signup",
        {
            "csrf_token": csrf_token(page.body),
            "name": "Asha Rao",
            "business_name": business,
            "business_email": email,
            "sending_domain": domain,
            "intended_use": "Send invoices and updates to our customers.",
            "terms_accepted": "yes",
        },
    )
    assert signed_up.status == HTTP_OK, signed_up.body
    assert "Enter the code we emailed you" in signed_up.body
    return signed_up.body


def verify_code(client: HttpClient, page_body: str, code: str) -> str:
    verified = client.request(
        "POST",
        "/setup/verify",
        {"csrf_token": csrf_token(page_body), "code": code},
    )
    assert verified.status == HTTP_OK, verified.body
    return verified.body


def domain_proof_from(body: str) -> tuple[str, str]:
    name = re.search(r"(_claims-mailer\.[\w.-]+)", body)
    value = re.search(r"(claims-mailer-verify=[\w-]+)", body)
    assert name is not None and value is not None, body
    return name.group(1), value.group(1)


def approve_with_domain_proof(client: HttpClient, env: ServiceEnv, body: str) -> None:
    txt_name, txt_value = domain_proof_from(body)
    env.dns.add(txt_name, txt_value)
    checked = client.request("POST", "/setup/check", {"csrf_token": csrf_token(body)})
    assert checked.status == HTTP_OK, checked.body
    assert "Verification in progress" in checked.body
    for kind in DOCUMENT_KINDS:
        page = client.request("GET", "/setup")
        upload_document(client, page.body, kind)
    account = env.deps.accounts.list_all()[0]
    sign_checklist(env, int(account.id))
    approved = service_review.decide_review(
        env.deps, account.id, True, "checklist checked"
    )
    assert isinstance(approved, Ok), approved
    issue_activation_notice(env, int(account.id))
    page = client.request("GET", "/setup")
    checked = client.request(
        "POST", "/setup/check", {"csrf_token": csrf_token(page.body)}
    )
    assert checked.status == HTTP_OK, checked.body
    assert "approved and licensed" in checked.body


def relogin(client: HttpClient, service: ServiceEnv, email: str) -> None:
    page = client.request("GET", "/setup")
    sent = client.request(
        "POST",
        "/setup/login",
        {"csrf_token": csrf_token(page.body), "business_email": email},
    )
    assert sent.status == HTTP_OK, sent.body
    body = verify_code(client, sent.body, service.mailer.sent[-1].code)
    assert "approved and licensed" in body


def save_settings(client: HttpClient, domain: str, business: str) -> None:
    page = client.request("GET", "/settings")
    saved = client.request(
        "POST",
        "/settings",
        {
            "csrf_token": csrf_token(page.body),
            "business_name": business,
            "business_domain": domain,
            "from_name": business,
            "from_address": f"hello@send.{domain}",
            "reply_to_address": f"support@{domain}",
            "postal_address": "42 Widget Way, Austin, TX 78701",
            "daily_cap": "300",
            "ses_region": "ap-south-1",
            "ses_access_key_id": "",
            "ses_secret": "",
        },
    )
    assert saved.status == HTTP_REDIRECT, saved.body


def post_step(
    client: HttpClient, page_body: str, action: str, fields: dict[str, str]
) -> None:
    form = {"csrf_token": csrf_token(page_body)}
    form.update(fields)
    saved = client.request("POST", f"/ses-setup/{action}", form)
    assert saved.status == HTTP_REDIRECT, saved.body


def run_ses_wizard(client: HttpClient, domain: str, inbox: str) -> None:
    page = client.request("GET", "/ses-setup/1")
    post_step(client, page.body, "region", {"region": "ap-south-1"})
    page = client.request("GET", "/ses-setup/2")
    assert "v=spf1 include:amazonses.com ~all" in page.body
    post_step(client, page.body, "subdomain", {"sending_subdomain": f"send.{domain}"})
    page = client.request("GET", "/ses-setup/3")
    post_step(client, page.body, "test-inboxes", {"test_inbox": inbox})
    page = client.request("GET", "/ses-setup/4")
    assert "6,600 messages per month" in page.body
    post_step(
        client,
        page.body,
        "production",
        {"website_url": f"https://{domain}", "production_requested": "1"},
    )
    page = client.request("GET", "/ses-setup/5")
    assert "ses:SendEmail" in page.body
    post_step(
        client,
        page.body,
        "credentials",
        {
            "ses_access_key_id": "AKIAE2EEXAMPLE000000",
            "ses_secret": "e2e-fake-secret-value",
        },
    )
    page = client.request("GET", "/ses-setup/6")
    ran = client.request(
        "POST", "/ses-setup/simulator", {"csrf_token": csrf_token(page.body)}
    )
    assert ran.status == HTTP_REDIRECT
    page = client.request("GET", "/ses-setup/6")
    assert "Simulator test passed" in page.body


def save_template(client: HttpClient, subject: str, body: str) -> tuple[int, str]:
    page = client.request("GET", "/step1")
    response = client.request(
        "POST",
        "/template",
        {"subject": subject, "body": body, "csrf_token": csrf_token(page.body)},
    )
    return response.status, response.body


def import_and_schedule(client: HttpClient, desktop: DesktopEnv, csv_text: str) -> None:
    page = client.request("GET", "/step1")
    report = client.upload(
        "/upload", "list.csv", csv_text.encode(), csrf_token(page.body)
    )
    assert report.status == HTTP_OK, report.body
    campaigns = SqliteCampaignRepository(desktop.database).list_recent(1)
    assert campaigns, report.body
    campaign_id = str(int(campaigns[0].id))
    step2 = client.request("GET", "/step2")
    confirm = client.request(
        "POST",
        "/schedule/confirm",
        {"campaign_id": campaign_id, "csrf_token": csrf_token(step2.body)},
    )
    assert confirm.status == HTTP_OK, confirm.body
    done = client.request(
        "POST",
        "/schedule",
        {"campaign_id": campaign_id, "csrf_token": csrf_token(confirm.body)},
    )
    assert done.status == HTTP_REDIRECT, done.body


def tick_until_sent(desktop: DesktopEnv, expected: int) -> int:
    sent = 0
    for _ in range(24):
        sent += tick(desktop.runtime.sending_deps).sent
        if sent >= expected:
            return sent
        desktop.clock.value += timedelta(minutes=15)
    return sent


def marketing(env: DesktopEnv) -> list[RenderedMessage]:
    return [
        message
        for message in env.gateway.sent_messages
        if isinstance(message, RenderedMessage)
    ]


def admin_headers(client: JsonClient) -> dict[str, str]:
    login = client.request("POST", "/admin/login", {"admin_token": ADMIN_TOKEN})
    assert login.status == HTTP_OK, login.body
    cookie = login.headers["set-cookie"].split(";")[0]
    return {"Cookie": cookie, "X-CSRF-Token": str(login.body["csrf_token"])}


def upload_document(client: HttpClient, page_body: str, kind: str) -> None:
    boundary = "----e2e-boundary"
    parts = []
    for name, value in (("csrf_token", csrf_token(page_body)), ("kind", kind)):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="document"; filename="{kind}.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
        + "%PDF-1.4\n"
        + f"document-{kind} " * 8
        + f"\r\n--{boundary}--\r\n"
    )
    request = urllib.request.Request(
        client.base_url + "/setup/document",
        data="".join(parts).encode(),
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    cookie = "; ".join(f"{item.name}={item.value}" for item in client.jar)
    request.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status, body = response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        status, body = error.code, error.read().decode()
    assert status in (HTTP_OK, HTTP_REDIRECT), body
