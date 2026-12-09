import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from mailer.infra.mail.fake_gateway import FakeGatewayCrash
from tools.driver.browser import DriverSession, launch_browser, new_session
from tools.driver.evidence import EvidenceRecorder
from tools.driver.harness import DriverHarness, start_harness
from tools.driver.scenarios import FEATURE_IDS, SCENARIOS

FEATURE_FAILURES = (AssertionError, PlaywrightError, FakeGatewayCrash)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="tools.driver")
    parser.add_argument("--chromium-path", default=None)
    parser.add_argument("--artifacts", default="artifacts")
    return parser.parse_args()


def prepare_artifacts(artifacts_dir: Path) -> None:
    if artifacts_dir.exists():
        shutil.rmtree(artifacts_dir)
    artifacts_dir.mkdir(parents=True)


def run_feature(session: DriverSession, feature_id: str) -> None:
    recorder = session.recorder
    recorder.begin_feature(feature_id)
    try:
        SCENARIOS[feature_id](session)
    except FEATURE_FAILURES as error:
        recorder.fail(f"{type(error).__name__}: {error}")
    evidence = recorder.features[feature_id]
    sys.stdout.write(
        f"{feature_id} {evidence.status} "
        f"({evidence.assertions} assertions, "
        f"{len(evidence.screenshots)} screenshots)\n"
    )
    for failure in evidence.failures:
        sys.stdout.write(f"  failure: {failure}\n")


def run_driver(chromium_path: str | None, artifacts_dir: Path) -> int:
    prepare_artifacts(artifacts_dir)
    recorder = EvidenceRecorder(artifacts_dir)
    with tempfile.TemporaryDirectory(prefix="mailer-driver-") as work:
        harness = start_harness(Path(work))
        try:
            run_scenarios(harness, recorder, chromium_path)
        finally:
            harness.stop()
            report = recorder.write_report(harness.clock.now().isoformat())
    sys.stdout.write(f"Report: {report}\n")
    sys.stdout.write(
        f"Axe serious/critical nodes: {recorder.axe_serious_total()} "
        f"across {len(recorder.axe_results)} screens\n"
    )
    return 0 if recorder.all_passed() else 1


def run_scenarios(
    harness: DriverHarness, recorder: EvidenceRecorder, chromium_path: str | None
) -> None:
    with sync_playwright() as playwright:
        browser = launch_browser(playwright, chromium_path)
        try:
            session = new_session(harness, recorder, browser)
            for feature_id in FEATURE_IDS:
                run_feature(session, feature_id)
        finally:
            browser.close()


def main() -> int:
    args = parse_args()
    chromium_path = str(args.chromium_path) if args.chromium_path else None
    return run_driver(chromium_path, Path(str(args.artifacts)))


if __name__ == "__main__":
    raise SystemExit(main())
