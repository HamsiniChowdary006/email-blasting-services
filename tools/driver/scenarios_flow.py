from mailer.domain.records import CampaignStatus, SuppressionReason
from tools.driver.browser import (
    DriverSession,
    download_text,
    ensure_logged_in,
    goto,
    upload_file,
    write_input,
)
from tools.driver.evidence import light
from tools.driver.harness import COMPANY_NAME, POSTAL_ADDRESS

HEADER = "email,first_name,last_name,company,list_type\n"
BLOCKED_EMAIL = "blocked@example.com"
MAIN_RECIPIENTS = 60
COLD_RECIPIENTS = 55
SKIPPED_LINES = 4


def preview_csv() -> str:
    return HEADER + "preview@example.com,Preview,Person,Acme,cold\n"


def main_csv() -> str:
    rows = [
        f"user{index:02d}@example.com,First{index:02d},Last{index:02d},Acme,"
        f"{'opt_in' if index > COLD_RECIPIENTS else 'cold'}"
        for index in range(1, MAIN_RECIPIENTS + 1)
    ]
    rows.append("user01@example.com,First01,Last01,Acme,cold")
    rows.append("not-an-email,Bad,Row,Acme,cold")
    rows.append(f"{BLOCKED_EMAIL},Blocked,Person,Acme,cold")
    return HEADER + "\n".join(rows) + "\n"


def too_many_csv() -> str:
    rows = [
        f"big{index:03d}@example.com,Big{index:03d},Row,Acme,cold"
        for index in range(1, 502)
    ]
    return HEADER + "\n".join(rows) + "\n"


def save_template(session: DriverSession, subject: str, body: str) -> None:
    page = session.page
    page.locator("#subject").fill(subject)
    page.locator("#body").fill(body)
    page.get_by_role("button", name="Save message").click()


def f02_template(session: DriverSession) -> None:
    recorder = session.recorder
    page = session.page
    ensure_logged_in(session, "/step1")
    recorder.expect_visible(
        page.get_by_role("heading", name="Step 1 of 2: Your message and your list"),
        "step 1 heading is shown",
    )
    recorder.run_axe(page, "step1")
    recorder.capture_variants(page, "step1")
    footer = page.locator(".locked-footer")
    recorder.expect_text(footer, COMPANY_NAME, "locked footer names the company")
    recorder.expect_text(
        footer, POSTAL_ADDRESS, "locked footer shows the postal address"
    )
    recorder.expect_text(
        footer, "Unsubscribe link", "locked footer shows the unsubscribe link"
    )
    recorder.check(
        footer.locator("input, textarea, button").count() == 0,
        "locked footer has no editable controls",
    )
    save_template(session, "Hello {{first_name}}", "Hi {{frist_name}}, your update.")
    recorder.expect_visible(
        page.get_by_text(
            "{{frist_name}} isn't a known placeholder. Did you mean {{first_name}}?"
        ),
        "unknown placeholder suggests the closest known placeholder",
    )
    recorder.screenshot(page, light("template-error"))
    save_template(
        session,
        "Hello {{first_name}}, a quick update",
        "Hi {{first_name}} {{last_name}} from {{company}},\n\n"
        "Your claim update is ready. Reply to this email and we will help.\n\n"
        "Best regards",
    )
    recorder.expect_visible(
        page.get_by_text("Your message was saved."), "valid template is saved"
    )
    recorder.screenshot(page, light("template-saved"))
    upload_file(session, write_input(session, "preview-list.csv", preview_csv()))
    goto(session, "/step2")
    recorder.expect_visible(
        page.get_by_text("preview@example.com"), "preview addresses the first recipient"
    )
    recorder.expect_visible(
        page.get_by_text("Hello Preview, a quick update"),
        "preview fills the subject placeholder",
    )
    preview = page.locator(".preview")
    recorder.expect_text(
        preview, "Hi Preview Person from Acme,", "preview fills body placeholders"
    )
    recorder.expect_text(preview, POSTAL_ADDRESS, "preview shows the postal footer")
    recorder.expect_text(
        preview, "Unsubscribe:", "preview shows the unsubscribe footer"
    )
    recorder.screenshot(page, light("step2-preview"))


def f03_upload(session: DriverSession) -> None:
    recorder = session.recorder
    harness = session.harness
    page = session.page
    harness.suppressions.add(
        harness.address(BLOCKED_EMAIL),
        SuppressionReason.MANUAL,
        harness.clock.now(),
        None,
    )
    upload_file(session, write_input(session, "claims-list.csv", main_csv()))
    recorder.expect_visible(
        page.get_by_role("heading", name="List checked"), "import report is shown"
    )
    recorder.expect_visible(
        page.get_by_text("60 people will be emailed."), "report keeps 60 people"
    )
    recorder.expect_visible(page.get_by_text("3 skipped:"), "report skips 3 rows")
    recorder.expect_visible(
        page.get_by_text("1 invalid addresses"), "report counts invalid addresses"
    )
    recorder.expect_visible(
        page.get_by_text("1 duplicates"), "report counts duplicates"
    )
    recorder.expect_visible(
        page.get_by_text("1 previously unsubscribed or suppressed"),
        "report counts suppressed addresses",
    )
    recorder.expect_visible(
        page.get_by_text("55 cold, 5 opted in."), "report splits list types"
    )
    recorder.run_axe(page, "step1-report")
    recorder.capture_variants(page, "step1-report")
    draft = harness.campaign_with_status(CampaignStatus.DRAFT)
    recorder.check(draft is not None, "upload creates a draft campaign")
    if draft is None:
        return
    session.state.campaign_a = draft.id
    recorder.check(
        len(harness.campaign_rows(draft.id)) == MAIN_RECIPIENTS,
        "draft stores 60 recipients",
    )
    skipped = download_text(
        session, "Download the list of skipped rows", "skipped-rows.csv"
    )
    recorder.check(
        skipped.startswith("row,email,reason,detail"), "skipped CSV has its header"
    )
    recorder.check(
        len(skipped.strip().splitlines()) == SKIPPED_LINES, "skipped CSV has 3 rows"
    )
    for expected in ("duplicate", "invalid_email", "suppressed", BLOCKED_EMAIL):
        recorder.check(expected in skipped, f"skipped CSV records {expected}")
    upload_file(session, write_input(session, "too-many.csv", too_many_csv()))
    recorder.expect_visible(
        page.get_by_text(
            "This file has 501 valid addresses. The limit is 500. "
            "Split the file and upload it again."
        ),
        "too-many-rows file is rejected with the exact count",
    )
    recorder.screenshot(page, light("upload-too-many"))
    surviving = harness.campaign_with_status(CampaignStatus.DRAFT)
    recorder.check(
        surviving is not None and surviving.id == draft.id,
        "rejected file imports nothing",
    )
