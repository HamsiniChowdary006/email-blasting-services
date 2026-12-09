import hashlib
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, ViewportSize

from mailer.domain.values import CampaignId
from tools.driver.evidence import EvidenceRecorder
from tools.driver.harness import CLIENT_EMAIL, DriverHarness

CHROMIUM_CANDIDATES = ("chromium", "google-chrome", "chromium-browser")
META_CHROMIUM = Path("/opt/meta-chromium/chrome")
LAUNCH_ARGS = ["--no-sandbox", "--disable-dev-shm-usage"]
DESKTOP_VIEWPORT: ViewportSize = {"width": 1280, "height": 800}
STEP_MINUTES = 15
COOLDOWN_SECONDS = 35
LOGIN_ATTEMPTS = 3


@dataclass
class NarrativeState:
    campaign_a: CampaignId | None = None
    campaign_b: CampaignId | None = None
    breakdown: list[tuple[str, int]] = field(default_factory=list)
    unsubscribed_email: str = ""
    resent_email: str = ""
    crash_sent_email: str = ""


@dataclass
class DriverSession:
    harness: DriverHarness
    recorder: EvidenceRecorder
    browser: Browser
    client_context: BrowserContext
    page: Page
    state: NarrativeState = field(default_factory=NarrativeState)
    admin_context: BrowserContext | None = None
    admin_page: Page | None = None


def discover_chromium(explicit: str | None) -> str | None:
    if explicit:
        if not Path(explicit).is_file():
            raise RuntimeError(f"Chromium path does not exist: {explicit}")
        return explicit
    for candidate in CHROMIUM_CANDIDATES:
        found = shutil.which(candidate)
        if found:
            return found
    if META_CHROMIUM.is_file():
        return str(META_CHROMIUM)
    return None


def hatch_policy_args() -> list[str]:
    policy_path = Path(tempfile.gettempdir()) / "mailer-driver-webgl-policy.txt"
    policy_path.write_text("hatch-webgl-all-origins-v1\n", encoding="utf-8")
    digest = hashlib.sha256(policy_path.read_bytes()).hexdigest()
    return [
        f"--hatch-webgl-allowed-domains-file={policy_path}",
        f"--hatch-webgl-allowed-domains-sha256={digest}",
    ]


def launch_browser(playwright: Playwright, explicit: str | None) -> Browser:
    chromium_path = discover_chromium(explicit)
    bundled = Path(playwright.chromium.executable_path)
    if chromium_path is None or (
        chromium_path == str(META_CHROMIUM) and bundled.is_file()
    ):
        return playwright.chromium.launch(headless=True, args=LAUNCH_ARGS)
    args = list(LAUNCH_ARGS)
    if chromium_path == str(META_CHROMIUM):
        args.extend(hatch_policy_args())
    return playwright.chromium.launch(
        headless=True, executable_path=chromium_path, args=args
    )


def new_session(
    harness: DriverHarness, recorder: EvidenceRecorder, browser: Browser
) -> DriverSession:
    context = browser.new_context(
        viewport=DESKTOP_VIEWPORT, color_scheme="light", bypass_csp=True
    )
    return DriverSession(
        harness=harness,
        recorder=recorder,
        browser=browser,
        client_context=context,
        page=context.new_page(),
    )


def admin_page(session: DriverSession) -> Page:
    if session.admin_page is None:
        context = session.browser.new_context(
            viewport=DESKTOP_VIEWPORT, color_scheme="light", bypass_csp=True
        )
        session.admin_context = context
        session.admin_page = context.new_page()
    return session.admin_page


def recipient_page(session: DriverSession) -> Page:
    context = session.browser.new_context(
        viewport={"width": 360, "height": 740}, color_scheme="light", bypass_csp=True
    )
    return context.new_page()


def goto(session: DriverSession, path: str) -> None:
    session.page.goto(session.harness.base_url + path)


def goto_admin(session: DriverSession, path: str) -> None:
    admin_page(session).goto(session.harness.base_url + path)


def request_code(session: DriverSession) -> None:
    page = session.page
    before = session.harness.transactional_count()
    page.get_by_label("Email").fill(CLIENT_EMAIL)
    page.get_by_role("button", name="Send me a code").click()
    for _ in range(LOGIN_ATTEMPTS):
        if session.harness.transactional_count() > before:
            return
        session.harness.clock.advance(timedelta(seconds=COOLDOWN_SECONDS))
        page.get_by_role("button", name="Send a new code").click()
    raise AssertionError("No sign-in code arrived after resend attempts.")


def submit_code(session: DriverSession, code: str) -> None:
    session.page.get_by_label("Code").fill(code)
    session.page.get_by_role("button", name="Sign in", exact=True).click()


def login_client(session: DriverSession) -> None:
    goto(session, "/login")
    request_code(session)
    submit_code(session, session.harness.latest_otp_code())
    base_url = session.harness.base_url
    session.page.wait_for_url(lambda url: url == base_url + "/")


def ensure_logged_in(session: DriverSession, path: str = "/") -> None:
    goto(session, path)
    if "/login" in session.page.url:
        login_client(session)
        goto(session, path)


def advance_clock(
    session: DriverSession, target: datetime, ticking: bool = False
) -> None:
    clock = session.harness.clock
    while clock.now() < target:
        step = min(clock.now() + timedelta(minutes=STEP_MINUTES), target)
        clock.set_to(step)
        if ticking:
            session.harness.tick()
        touch_session(session)


def touch_session(session: DriverSession) -> None:
    goto(session, "/")
    if "/login" in session.page.url:
        login_client(session)


def write_input(session: DriverSession, filename: str, text: str) -> Path:
    directory = session.recorder.artifacts_dir / "inputs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    path.write_text(text, encoding="utf-8")
    return path


def upload_file(session: DriverSession, path: Path) -> None:
    ensure_logged_in(session, "/step1")
    session.page.set_input_files("#file", str(path))
    session.page.get_by_role("button", name="Upload list").click()


def download_text(session: DriverSession, link_name: str, filename: str) -> str:
    directory = session.recorder.artifacts_dir / "downloads"
    directory.mkdir(parents=True, exist_ok=True)
    with session.page.expect_download() as download_info:
        session.page.get_by_role("link", name=link_name).click()
    target = directory / filename
    download_info.value.save_as(str(target))
    return target.read_text(encoding="utf-8")


def schedule_current_campaign(session: DriverSession, total: int) -> None:
    goto(session, "/step2")
    button_name = f"Schedule {total} emails"
    session.page.get_by_role("button", name=button_name).click()
    session.page.get_by_role("button", name=button_name).click()
    session.page.wait_for_url(lambda url: "notice=scheduled" in url)
