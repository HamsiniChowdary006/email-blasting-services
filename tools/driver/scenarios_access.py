import json
from datetime import timedelta

from playwright.sync_api import Page

from mailer.domain.states import RecipientStatus
from tools.driver.browser import (
    DriverSession,
    admin_page,
    advance_clock,
    ensure_logged_in,
    goto,
    goto_admin,
    login_client,
    request_code,
    submit_code,
)
from tools.driver.evidence import as_mapping, as_text, light
from tools.driver.harness import ADMIN_PASSWORD

GENERIC_MESSAGE = "If that address is allowed, a code is on its way."
SUSPENDED_MESSAGE = "This account is currently unavailable. Contact your developer."
WRONG_ADMIN_MESSAGE = "That password didn't work."
RESENT_DELIVERIES = 2


def wrong_code_for(code: str) -> str:
    return "111111" if code == "000000" else "000000"


def session_cookie_present(session: DriverSession) -> bool:
    return any(
        cookie["name"] == "mailer_session" and bool(cookie["value"])
        for cookie in session.client_context.cookies()
    )


def f01_login(session: DriverSession) -> None:
    recorder = session.recorder
    page = session.page
    goto(session, "/login")
    recorder.expect_visible(
        page.get_by_role("heading", name="Sign in"), "login heading is shown"
    )
    recorder.run_axe(page, "login")
    recorder.capture_variants(page, "login")
    page.get_by_label("Email").fill("stranger@example.com")
    page.get_by_role("button", name="Send me a code").click()
    recorder.expect_visible(
        page.get_by_text(GENERIC_MESSAGE), "unknown email gets the generic message"
    )
    recorder.check(
        session.harness.transactional_count() == 0,
        "no code email is sent for an unknown address",
    )
    recorder.screenshot(page, light("login-generic"))
    goto(session, "/login")
    request_code(session)
    recorder.expect_visible(
        page.get_by_text(GENERIC_MESSAGE), "allowed email gets the generic message"
    )
    code = session.harness.latest_otp_code()
    submit_code(session, wrong_code_for(code))
    recorder.expect_visible(
        page.get_by_role("alert").get_by_text("That code didn't work. 4 tries left."),
        "wrong code shows tries left",
    )
    recorder.screenshot(page, light("login-wrong-code"))
    submit_code(session, code)
    recorder.expect_visible(
        page.get_by_role("heading", name="Dashboard"),
        "correct code reaches the dashboard",
    )
    recorder.check(session_cookie_present(session), "session cookie is set")
    recorder.expect_visible(
        page.get_by_text("Nothing scheduled. Start with step 1."),
        "empty dashboard explains the next step",
    )
    recorder.screenshot(page, light("dashboard-empty"))


def admin_login(session: DriverSession, password: str) -> Page:
    page = admin_page(session)
    goto_admin(session, "/admin/login")
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in", exact=True).click()
    return page


def suspend_client(session: DriverSession) -> Page:
    recorder = session.recorder
    page = admin_login(session, ADMIN_PASSWORD)
    recorder.expect_visible(
        page.get_by_role("heading", name="Developer admin"),
        "correct admin password reaches the admin page",
    )
    recorder.expect_visible(
        page.get_by_text("Active", exact=True), "license starts active"
    )
    recorder.run_axe(page, "admin")
    recorder.capture_variants(page, "admin")
    page.get_by_label("Reason (kept in the audit log)").fill("Driver suspension check")
    page.get_by_role("button", name="Suspend client access").click()
    recorder.expect_visible(
        page.get_by_role("heading", name="Suspend client access?"),
        "suspend asks for confirmation",
    )
    recorder.expect_visible(
        page.get_by_text("all sending will stop immediately"),
        "suspend confirmation restates the effect",
    )
    recorder.screenshot(page, light("suspend-confirm"))
    page.get_by_role("button", name="Suspend client access").click()
    recorder.expect_visible(
        page.get_by_text("Client access is suspended. Sending has stopped."),
        "suspend confirmation notice is shown",
    )
    recorder.expect_visible(
        page.get_by_text("Suspended", exact=True), "license badge shows suspended"
    )
    recorder.screenshot(page, light("admin-suspended"))
    return page


def check_client_blocked(session: DriverSession) -> None:
    recorder = session.recorder
    goto(session, "/")
    recorder.check("/login" in session.page.url, "client is redirected to sign in")
    recorder.expect_visible(
        session.page.get_by_text(SUSPENDED_MESSAGE),
        "suspended message is shown to the client",
    )
    recorder.screenshot(session.page, light("client-suspended"))
    deliveries_before = len(session.harness.marketing_deliveries())
    session.harness.clock.advance(timedelta(minutes=30))
    report = session.harness.tick()
    recorder.check(
        report.idle_reason == "license_suspended",
        "tick reports the suspended license",
    )
    recorder.check(
        len(session.harness.marketing_deliveries()) == deliveries_before,
        "no mail is delivered while suspended",
    )
    response = session.page.request.get(session.harness.base_url + "/healthz")
    payload = as_mapping(json.loads(response.text()))
    recorder.check(
        as_text(payload.get("license")) == "suspended",
        "health endpoint reports the suspended license",
    )
    recorder.check(
        as_text(payload.get("status")) == "degraded",
        "health endpoint reports degraded while suspended",
    )


def restore_client(session: DriverSession, page: Page) -> None:
    recorder = session.recorder
    recorder.expect_visible(
        page.get_by_text("license_suspended"), "audit log records the suspension"
    )
    page.get_by_role("button", name="Restore client access").click()
    recorder.expect_visible(
        page.get_by_role("heading", name="Restore client access?"),
        "restore asks for confirmation",
    )
    page.get_by_role("button", name="Restore client access").click()
    recorder.expect_visible(
        page.get_by_text("Client access is restored."), "restore notice is shown"
    )
    recorder.expect_visible(
        page.get_by_text("license_restored"), "audit log records the restore"
    )
    recorder.screenshot(page, light("admin-restored"))
    login_client(session)
    recorder.expect_visible(
        session.page.get_by_role("heading", name="Dashboard"),
        "client can sign in again after restore",
    )
    recorder.screenshot(session.page, light("dashboard-restored"))


def finish_campaigns(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    deadline = harness.clock.now() + timedelta(days=3)
    while harness.clock.now() < deadline and not all_sent(session):
        advance_clock(
            session,
            min(harness.clock.now() + timedelta(hours=2), deadline),
            ticking=True,
        )
    recorder.check(all_sent(session), "all campaign mail is sent after restore")
    check_delivery_invariants(session)
    ensure_logged_in(session, "/")
    recorder.screenshot(session.page, light("dashboard-complete"))


def all_sent(session: DriverSession) -> bool:
    harness = session.harness
    campaign_ids = [
        campaign_id
        for campaign_id in (session.state.campaign_a, session.state.campaign_b)
        if campaign_id is not None
    ]
    return all(
        row.status is RecipientStatus.SENT
        for campaign_id in campaign_ids
        for row in harness.campaign_rows(campaign_id)
    )


def check_delivery_invariants(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    unsubscribed = session.state.unsubscribed_email
    recorder.check(
        len(harness.deliveries_to(unsubscribed)) == 1,
        "unsubscribed address received only its original email",
    )
    resent = session.state.resent_email
    recorder.check(
        len(harness.deliveries_to(resent)) == RESENT_DELIVERIES,
        "resent needs-review address has the crash delivery plus one resend",
    )
    crash_sent = session.state.crash_sent_email
    recorder.check(
        len(harness.deliveries_to(crash_sent)) == 1,
        "needs-review address marked sent was not emailed again",
    )
    for campaign_id in (session.state.campaign_a, session.state.campaign_b):
        if campaign_id is None:
            continue
        for row in harness.campaign_rows(campaign_id):
            expected = 2 if row.email.value == resent else 1
            recorder.check(
                len(harness.deliveries_to(row.email.value)) == expected,
                f"{row.email.value} delivery count matches its resolution",
            )


def f10_admin_suspend(session: DriverSession) -> None:
    recorder = session.recorder
    page = admin_page(session)
    goto_admin(session, "/admin/login")
    recorder.expect_visible(
        page.get_by_role("heading", name="Developer sign in"),
        "admin sign-in heading is shown",
    )
    recorder.run_axe(page, "admin-login")
    recorder.capture_variants(page, "admin-login")
    page = admin_login(session, "not-the-admin-password")
    recorder.expect_visible(
        page.get_by_text(WRONG_ADMIN_MESSAGE), "wrong admin password is rejected"
    )
    recorder.screenshot(page, light("admin-wrong-password"))
    page = suspend_client(session)
    check_client_blocked(session)
    restore_client(session, page)
    finish_campaigns(session)
