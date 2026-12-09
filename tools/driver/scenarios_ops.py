from datetime import datetime, timedelta

from mailer.domain.records import CampaignStatus, Recipient
from mailer.domain.states import RecipientStatus
from mailer.infra.mail.fake_gateway import FakeGatewayCrash
from tools.driver.browser import (
    DriverSession,
    advance_clock,
    download_text,
    ensure_logged_in,
    recipient_page,
    schedule_current_campaign,
    upload_file,
    write_input,
)
from tools.driver.evidence import light, mobile
from tools.driver.harness import COMPANY_NAME
from tools.driver.scenarios_flow import HEADER
from tools.driver.scenarios_schedule import hourly_cap_holds

SECOND_COUNT = 12
TICK_LIMIT = 5
MIN_GAP_SECONDS = 20


def second_csv(unsubscribed: str) -> str:
    rows = [f"{unsubscribed},Again,Person,Acme,cold"]
    rows.extend(
        f"second{index:02d}@example.com,Second{index:02d},Person,Acme,cold"
        for index in range(1, SECOND_COUNT + 1)
    )
    return HEADER + "\n".join(rows) + "\n"


def masked(email_text: str) -> str:
    local, _separator, domain = email_text.partition("@")
    return f"{local[:1]}***@{domain}"


def f06_unsubscribe(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    deliveries = harness.marketing_deliveries()
    recorder.check(bool(deliveries), "a delivered email exists to unsubscribe from")
    message = deliveries[0]
    email_text = message.to.value
    session.state.unsubscribed_email = email_text
    recorder.check(
        not harness.suppressions.contains(harness.address(email_text)),
        "recipient is not suppressed before unsubscribing",
    )
    page = recipient_page(session)
    page.goto(harness.unsubscribe_url_for(message))
    recorder.expect_visible(
        page.get_by_role("heading", name="Unsubscribe"),
        "unsubscribe page heading is shown",
    )
    recorder.expect_visible(
        page.get_by_text(masked(email_text)), "unsubscribe page masks the address"
    )
    recorder.expect_visible(
        page.get_by_text(COMPANY_NAME), "unsubscribe page names the company"
    )
    recorder.run_axe(page, "unsubscribe")
    recorder.capture_variants(page, "unsubscribe")
    recorder.check(
        not harness.suppressions.contains(harness.address(email_text)),
        "opening the link does not unsubscribe yet",
    )
    page.get_by_role("button", name="Confirm unsubscribe").click()
    recorder.expect_visible(
        page.get_by_text(
            "You've been unsubscribed. You won't receive more emails from us."
        ),
        "confirmation page is shown",
    )
    recorder.screenshot(page, mobile("unsubscribe-done"))
    recorder.check(
        harness.suppressions.contains(harness.address(email_text)),
        "suppression row exists after confirming",
    )
    page.context.close()
    upload_file(
        session, write_input(session, "second-list.csv", second_csv(email_text))
    )
    recorder.expect_visible(
        session.page.get_by_text("12 people will be emailed."),
        "second list keeps the new addresses",
    )
    recorder.expect_visible(
        session.page.get_by_text("1 previously unsubscribed or suppressed"),
        "re-uploaded unsubscribed address is skipped",
    )
    recorder.screenshot(session.page, light("reupload-report"))
    draft = harness.campaign_with_status(CampaignStatus.DRAFT)
    recorder.check(draft is not None, "second upload creates a draft")
    if draft is None:
        return
    session.state.campaign_b = draft.id
    recorder.check(
        all(row.email.value != email_text for row in harness.campaign_rows(draft.id)),
        "second campaign excludes the unsubscribed address",
    )
    schedule_current_campaign(session, SECOND_COUNT)
    recorder.check(
        harness.status_count(draft.id, RecipientStatus.SCHEDULED) == SECOND_COUNT,
        "second campaign is scheduled",
    )
    advance_clock(
        session,
        harness.clock.now() + timedelta(hours=2),
        ticking=True,
    )
    recorder.check(
        len(harness.deliveries_to(email_text)) == 1,
        "later ticks never deliver to the unsubscribed address again",
    )
    recorder.check(
        harness.status_count(draft.id, RecipientStatus.SENT) >= 1,
        "second campaign delivers to its kept addresses",
    )


def f07_suppression(session: DriverSession) -> None:
    recorder = session.recorder
    page = session.page
    email_text = session.state.unsubscribed_email
    ensure_logged_in(session, "/suppression")
    recorder.expect_visible(
        page.get_by_role("heading", name="Suppression list"),
        "suppression heading is shown",
    )
    recorder.expect_visible(
        page.get_by_text("blocked@example.com"), "pre-seeded suppression is listed"
    )
    recorder.expect_visible(
        page.get_by_text("Added manually"), "manual reason label is shown"
    )
    recorder.expect_visible(
        page.get_by_text(email_text), "unsubscribed address is listed"
    )
    recorder.expect_visible(
        page.get_by_text("Unsubscribed", exact=True),
        "unsubscribed reason label is shown",
    )
    recorder.expect_visible(
        page.get_by_text("Dec 7, 2026").first, "suppression dates are shown"
    )
    recorder.expect_visible(
        page.get_by_text("These addresses will never be emailed."),
        "suppression page explains the list",
    )
    recorder.run_axe(page, "suppression")
    recorder.capture_variants(page, "suppression")
    exported = download_text(session, "Export CSV", "suppression-list.csv")
    recorder.check(exported.startswith("email,reason,date"), "export has its header")
    recorder.check(
        "blocked@example.com,manual" in exported, "export includes the manual row"
    )
    recorder.check(
        f"{email_text},unsubscribed" in exported, "export includes the unsubscribed row"
    )
    page.get_by_label("Search addresses").fill(email_text)
    page.get_by_role("button", name="Search").click()
    recorder.expect_visible(page.get_by_text(email_text), "search finds the address")
    recorder.expect_hidden(
        page.get_by_text("blocked@example.com"), "search filters other addresses out"
    )
    recorder.screenshot(page, light("suppression-search"))
    page.get_by_label("Search addresses").fill("no-such-address")
    page.get_by_role("button", name="Search").click()
    recorder.expect_visible(
        page.get_by_text("No suppressed addresses match."),
        "empty search explains itself",
    )
    recorder.screenshot(page, light("suppression-empty"))


def scheduled_times(session: DriverSession) -> dict[int, datetime]:
    return {
        int(row.id): row.send_at
        for row in session.harness.scheduled_rows()
        if row.send_at is not None
    }


def f08_pause_resume(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    page = session.page
    ensure_logged_in(session, "/")
    page.get_by_role("button", name="Pause sending").click()
    recorder.expect_visible(
        page.get_by_role("heading", name="Pause sending?"),
        "pause asks for confirmation",
    )
    page.get_by_role("button", name="Pause sending").click()
    recorder.expect_visible(
        page.get_by_text("Sending is paused. Nothing will be sent until you resume."),
        "paused banner is shown",
    )
    recorder.screenshot(page, light("dashboard-paused"))
    deliveries_before = len(harness.marketing_deliveries())
    advance_clock(session, harness.clock.now() + timedelta(hours=2))
    report = harness.tick()
    recorder.check(report.idle_reason == "paused", "tick reports the pause")
    recorder.check(
        len(harness.marketing_deliveries()) == deliveries_before,
        "nothing is delivered while paused",
    )
    before_resume = scheduled_times(session)
    ensure_logged_in(session, "/")
    page.get_by_role("button", name="Resume sending").click()
    recorder.expect_visible(
        page.get_by_text("Sending has resumed."),
        "resumed notice is shown",
    )
    recorder.screenshot(page, light("dashboard-resumed"))
    resume_time = harness.clock.now()
    after_resume = scheduled_times(session)
    replanned = [
        moment
        for recipient_id, moment in after_resume.items()
        if before_resume.get(recipient_id) != moment
    ]
    recorder.check(bool(replanned), "resume re-plans the remaining sends")
    recorder.check(
        all(moment >= resume_time for moment in replanned),
        "re-planned sends start after the resume moment",
    )
    ordered = sorted(replanned)
    recorder.check(
        all(
            (later - earlier).total_seconds() >= MIN_GAP_SECONDS
            for earlier, later in zip(ordered, ordered[1:], strict=False)
        ),
        "re-planned gaps respect the minimum gap",
    )
    recorder.check(
        hourly_cap_holds(sorted(after_resume.values())),
        "hourly cap holds after re-planning",
    )
    first_tick = harness.tick()
    recorder.check(
        first_tick.sent <= TICK_LIMIT, "first tick after resume does not burst"
    )
    advance_clock(session, harness.clock.now() + timedelta(minutes=45), ticking=True)
    recorder.check(
        len(harness.marketing_deliveries()) > deliveries_before,
        "deliveries resume after the pause",
    )


def drive_to_next_due(session: DriverSession) -> Recipient:
    harness = session.harness
    for _ in range(200):
        target = harness.next_scheduled()
        if target.send_at is None:
            raise AssertionError("Scheduled recipient has no send time.")
        if target.send_at <= harness.clock.now() + timedelta(minutes=5):
            break
        advance_clock(session, target.send_at - timedelta(minutes=5), ticking=True)
    target = harness.next_scheduled()
    if target.send_at is None:
        raise AssertionError("Scheduled recipient has no send time.")
    advance_clock(session, target.send_at)
    return target


def crash_next_send(session: DriverSession) -> Recipient:
    recorder = session.recorder
    harness = session.harness
    target = drive_to_next_due(session)
    deliveries_before = len(harness.deliveries_to(target.email.value))
    harness.gateway.crash_after_delivery_next()
    crashed = False
    for _ in range(36):
        try:
            harness.tick()
        except FakeGatewayCrash:
            crashed = True
            break
        harness.clock.set_to(harness.clock.now() + timedelta(minutes=5))
    recorder.check(crashed, "tick surfaces the simulated crash")
    recorder.check(
        len(harness.deliveries_to(target.email.value)) == deliveries_before + 1,
        "crash happens after the gateway delivered",
    )
    recorder.check(harness.recover() >= 1, "startup recovery parks the uncertain send")
    refreshed = harness.recipients.get(target.id)
    recorder.check(
        refreshed is not None and refreshed.status is RecipientStatus.NEEDS_REVIEW,
        "uncertain send becomes needs-review",
    )
    if refreshed is None:
        raise AssertionError("Crashed recipient disappeared.")
    return refreshed


def resolve_review(session: DriverSession, recipient: Recipient, button: str) -> None:
    page = session.page
    ensure_logged_in(session, "/")
    item = page.locator(".review-item", has_text=recipient.email.value)
    session.recorder.expect_visible(item, "dashboard lists the needs-review item")
    item.get_by_role("button", name=button).click()


def resolve_as_sent(session: DriverSession, recipient: Recipient) -> None:
    recorder = session.recorder
    harness = session.harness
    ensure_logged_in(session, "/")
    recorder.expect_visible(
        session.page.get_by_role("heading", name="Needs review"),
        "needs-review section is shown",
    )
    recorder.expect_visible(
        session.page.get_by_text("We're not sure this email went out."),
        "needs-review question is shown",
    )
    recorder.capture_variants(session.page, "dashboard-needs-review")
    deliveries_before = len(harness.deliveries_to(recipient.email.value))
    resolve_review(session, recipient, "It was sent")
    recorder.expect_visible(
        session.page.get_by_text("Marked as sent."), "sent resolution is confirmed"
    )
    resolved = harness.recipients.get(recipient.id)
    recorder.check(resolved is not None, "resolved recipient still exists")
    if resolved is None:
        return
    recorder.check(resolved.status is RecipientStatus.SENT, "recipient moves to sent")
    recorder.check(
        len(harness.deliveries_to(recipient.email.value)) == deliveries_before,
        "marking sent does not email again",
    )
    recorder.screenshot(session.page, light("needs-review-sent"))


def rescheduled_send_at(session: DriverSession, recipient: Recipient) -> datetime:
    recorder = session.recorder
    rescheduled = session.harness.recipients.get(recipient.id)
    recorder.check(rescheduled is not None, "rescheduled recipient still exists")
    if rescheduled is None:
        raise AssertionError("Rescheduled recipient disappeared.")
    recorder.check(
        rescheduled.status is RecipientStatus.SCHEDULED,
        "recipient returns to scheduled",
    )
    recorder.check(rescheduled.send_at is not None, "rescheduled send time exists")
    if rescheduled.send_at is None:
        raise AssertionError("Rescheduled recipient has no send time.")
    recorder.check(
        rescheduled.send_at > session.harness.clock.now(),
        "rescheduled send time is in the future",
    )
    return rescheduled.send_at


def verify_resent(session: DriverSession, recipient: Recipient) -> None:
    recorder = session.recorder
    harness = session.harness
    deliveries_before = len(harness.deliveries_to(recipient.email.value))
    advance_clock(session, rescheduled_send_at(session, recipient), ticking=True)
    for _ in range(12):
        current = harness.recipients.get(recipient.id)
        if current is not None and current.status is RecipientStatus.SENT:
            break
        advance_clock(
            session, harness.clock.now() + timedelta(minutes=10), ticking=True
        )
    final = harness.recipients.get(recipient.id)
    recorder.check(final is not None, "resent recipient still exists")
    if final is None:
        return
    recorder.check(final.status is RecipientStatus.SENT, "resent recipient is sent")
    recorder.check(
        len(harness.deliveries_to(recipient.email.value)) == deliveries_before + 1,
        "resent recipient is delivered exactly once more",
    )


def f09_needs_review(session: DriverSession) -> None:
    recorder = session.recorder
    first = crash_next_send(session)
    session.state.crash_sent_email = first.email.value
    resolve_as_sent(session, first)
    second = crash_next_send(session)
    session.state.resent_email = second.email.value
    resolve_review(session, second, "Send it again")
    recorder.expect_visible(
        session.page.get_by_text("It will be sent again at its new scheduled time."),
        "resend resolution is confirmed",
    )
    recorder.screenshot(session.page, light("needs-review-again"))
    verify_resent(session, second)
