import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from mailer.domain.records import CampaignStatus
from mailer.domain.states import RecipientStatus
from tools.driver.browser import DriverSession, advance_clock, ensure_logged_in, goto
from tools.driver.evidence import light
from tools.driver.harness import POSTAL_ADDRESS

SEND_ZONE = ZoneInfo("America/New_York")
WINDOW_START = time(8)
WINDOW_END = time(18)
MIN_GAP_SECONDS = 20
MAX_PER_HOUR = 75
BREAKDOWN_DAYS = 2
MONDAY_DAY = 7
TUESDAY_DAY = 8
DAY_ONE_SENDS = 50
DAY_TWO_SENDS = 10
MIN_PROGRESS_SENDS = 5
BIG_COUNT_PATTERN = re.compile(r'class="big-count">(\d+) / (\d+)')


def read_breakdown(session: DriverSession) -> list[tuple[str, int]]:
    rows = session.page.locator("table tbody tr")
    breakdown: list[tuple[str, int]] = []
    for index in range(rows.count()):
        cells = rows.nth(index).locator("td").all_inner_texts()
        breakdown.append((cells[0], int(cells[1])))
    return breakdown


def f04_review_schedule(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    page = session.page
    goto(session, "/step2")
    recorder.expect_visible(
        page.get_by_role("heading", name="Step 2 of 2: Review and schedule"),
        "step 2 heading is shown",
    )
    recorder.expect_visible(
        page.get_by_text("user01@example.com"), "preview uses the first recipient"
    )
    recorder.expect_visible(
        page.get_by_text("Hello First01, a quick update"),
        "preview renders the first recipient subject",
    )
    preview = page.locator(".preview")
    recorder.expect_text(
        preview,
        "Hi First01 Last01 from Acme,",
        "preview renders the first recipient body",
    )
    recorder.expect_text(preview, POSTAL_ADDRESS, "preview keeps the postal footer")
    recorder.expect_visible(
        page.get_by_text(
            "60 emails will be sent individually, spread between "
            "8:00 AM and 6:00 PM (EST)."
        ),
        "plan summary names the window",
    )
    breakdown = read_breakdown(session)
    session.state.breakdown = breakdown
    recorder.check(
        len(breakdown) == BREAKDOWN_DAYS, "plan breakdown spans two sending days"
    )
    recorder.expect_visible(
        page.get_by_role("button", name="Send 60 emails now"),
        "send now choice is shown beside schedule",
    )
    recorder.run_axe(page, "step2")
    recorder.capture_variants(page, "step2")
    recorder.screenshot_for(page, "F-15", light("step2-plan"))
    page.get_by_role("button", name="Schedule 60 emails").click()
    recorder.expect_visible(
        page.get_by_role("heading", name="Schedule 60 emails?"),
        "schedule asks for confirmation",
    )
    recorder.expect_visible(
        page.get_by_text("You can pause or cancel any time, but you can't edit them."),
        "schedule confirmation restates the consequence",
    )
    recorder.screenshot(page, light("schedule-confirm"))
    page.get_by_role("button", name="Schedule 60 emails").click()
    recorder.expect_visible(
        page.get_by_text("Your emails are scheduled."),
        "dashboard confirms scheduling",
    )
    campaign_id = session.state.campaign_a
    recorder.check(campaign_id is not None, "campaign A is tracked")
    if campaign_id is None:
        return
    campaign = harness.campaigns.get(campaign_id)
    recorder.check(
        campaign is not None and campaign.status is CampaignStatus.SCHEDULED,
        "campaign status is scheduled in the database",
    )
    rows = harness.campaign_rows(campaign_id)
    recorder.check(
        all(row.status is RecipientStatus.SCHEDULED for row in rows),
        "every recipient is scheduled",
    )
    recorder.check(
        all(row.send_at is not None for row in rows), "every recipient has a send time"
    )


def local_send_times(session: DriverSession) -> list[datetime]:
    campaign_id = session.state.campaign_a
    if campaign_id is None:
        return []
    return sorted(
        row.send_at
        for row in session.harness.campaign_rows(campaign_id)
        if row.send_at is not None
    )


def gaps_hold(times: list[datetime]) -> bool:
    return all(
        (later - earlier).total_seconds() >= MIN_GAP_SECONDS
        for earlier, later in zip(times, times[1:], strict=False)
    )


def hourly_cap_holds(times: list[datetime]) -> bool:
    return all(
        sum(1 for moment in times if start <= moment < start + timedelta(hours=1))
        <= MAX_PER_HOUR
        for start in times
    )


def f15_cap_rollover(session: DriverSession) -> None:
    recorder = session.recorder
    recorder.check(
        [count for _day, count in session.state.breakdown] == [50, 10],
        "breakdown plans 50 today and 10 on the next sending day",
    )
    recorder.check(
        session.state.breakdown[0][0] == "Monday, December 7",
        "breakdown starts on Monday",
    )
    recorder.check(
        session.state.breakdown[1][0] == "Tuesday, December 8",
        "breakdown rolls over to Tuesday",
    )
    times = local_send_times(session)
    monday = [
        moment for moment in times if moment.astimezone(SEND_ZONE).day == MONDAY_DAY
    ]
    tuesday = [
        moment for moment in times if moment.astimezone(SEND_ZONE).day == TUESDAY_DAY
    ]
    recorder.check(len(monday) == DAY_ONE_SENDS, "database plans 50 sends on day one")
    recorder.check(len(tuesday) == DAY_TWO_SENDS, "database plans 10 sends on day two")
    recorder.check(
        all(
            WINDOW_START <= moment.astimezone(SEND_ZONE).time() < WINDOW_END
            for moment in times
        ),
        "every send sits inside the sending window",
    )
    recorder.check(gaps_hold(monday), "day one gaps respect the minimum gap")
    recorder.check(gaps_hold(tuesday), "day two gaps respect the minimum gap")
    recorder.check(hourly_cap_holds(times), "hourly cap holds across the plan")
    ensure_logged_in(session, "/")
    recorder.expect_visible(
        session.page.get_by_text("0 / 50"), "dashboard plans 50 sends today"
    )
    recorder.screenshot(session.page, light("dashboard-plan"))


def fragment_counts(session: DriverSession) -> tuple[int, int]:
    response = session.page.request.get(
        session.harness.base_url + "/dashboard/fragment"
    )
    match = BIG_COUNT_PATTERN.search(response.text())
    if match is None:
        raise AssertionError("Dashboard fragment has no today counts.")
    return int(match.group(1)), int(match.group(2))


def f05_monitor(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    campaign_id = session.state.campaign_a
    recorder.check(campaign_id is not None, "campaign A is tracked")
    if campaign_id is None:
        return
    before = fragment_counts(session)
    recorder.check(before == (0, 50), "fragment starts at 0 of 50")
    advance_clock(session, datetime(2026, 12, 7, 16, 30, tzinfo=UTC), ticking=True)
    sent = harness.status_count(campaign_id, RecipientStatus.SENT)
    recorder.check(sent >= MIN_PROGRESS_SENDS, "sends progress as the clock advances")
    recorder.check(
        len(harness.marketing_deliveries()) == sent,
        "gateway deliveries match the sent count",
    )
    after = fragment_counts(session)
    recorder.check(after[0] == sent, "polling fragment reflects the new counts")
    recorder.check(after[0] > before[0], "fragment counts increase after ticking")
    ensure_logged_in(session, "/")
    page = session.page
    recorder.expect_visible(
        page.get_by_text(f"{sent} / 50"), "dashboard shows today's progress"
    )
    timeline_label = page.locator(".timeline").get_attribute("aria-label") or ""
    percent_match = re.search(r"(\d+)%", timeline_label)
    percent = int(percent_match.group(1)) if percent_match is not None else 0
    recorder.check(percent > 0, "timeline progress moves past zero")
    recorder.expect_visible(
        page.get_by_role("heading", name="Recent activity"),
        "recent activity is listed",
    )
    recorder.expect_visible(
        page.get_by_text("u***@example.com").first,
        "recent activity masks recipient addresses",
    )
    recorder.run_axe(page, "dashboard")
    recorder.capture_variants(page, "dashboard")
    goto(session, "/status")
    recorder.expect_visible(
        page.get_by_role("heading", name="Status"), "status heading is shown"
    )
    recorder.expect_visible(
        page.get_by_text("Sender verified"), "status lists sender verification"
    )
    recorder.expect_visible(
        page.get_by_text("Test mode: the fake mail gateway counts as verified."),
        "status explains test mode",
    )
    recorder.run_axe(page, "status")
    recorder.capture_variants(page, "status")
