from pathlib import Path
from typing import cast

from playwright.sync_api import Page
from tools.driver.evidence import EvidenceRecorder, light


class StubPage:
    def __init__(self) -> None:
        self.screenshot_paths: list[str] = []

    def screenshot(self, *, path: str, full_page: bool) -> None:
        assert full_page
        self.screenshot_paths.append(path)


def test_screenshot_for_unstarted_feature_creates_its_evidence(tmp_path: Path) -> None:
    recorder = EvidenceRecorder(tmp_path)
    page = StubPage()

    relative = recorder.screenshot_for(cast(Page, page), "F-15", light("step2-plan"))

    assert relative == "F-15/step2-plan-1280-light.png"
    assert recorder.features["F-15"].screenshots == [relative]
    assert page.screenshot_paths == [str(tmp_path / relative)]
