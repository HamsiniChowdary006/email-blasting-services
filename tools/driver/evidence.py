import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from playwright.sync_api import Locator, Page, expect

AXE_SCRIPT = Path(__file__).parent / "vendor" / "axe.min.js"
SERIOUS_IMPACTS = ("serious", "critical")
AXE_RUN_EXPRESSION = "() => axe.run()"


class DriverAssertionError(AssertionError):
    pass


@dataclass(frozen=True)
class Shot:
    slug: str
    width: int
    theme: str


def light(slug: str) -> Shot:
    return Shot(slug, 1280, "light")


def mobile(slug: str) -> Shot:
    return Shot(slug, 360, "light")


@dataclass(frozen=True)
class AxeViolation:
    rule_id: str
    impact: str
    node_count: int
    help_text: str


@dataclass(frozen=True)
class AxeScreenResult:
    screen: str
    violations: tuple[AxeViolation, ...]

    @property
    def serious_count(self) -> int:
        return sum(
            violation.node_count
            for violation in self.violations
            if violation.impact in SERIOUS_IMPACTS
        )

    @property
    def serious_rules(self) -> tuple[str, ...]:
        return tuple(
            violation.rule_id
            for violation in self.violations
            if violation.impact in SERIOUS_IMPACTS
        )


@dataclass
class FeatureEvidence:
    feature_id: str
    assertions: int = 0
    screenshots: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "fail" if self.failures else "pass"


class EvidenceRecorder:
    def __init__(self, artifacts_dir: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.features: dict[str, FeatureEvidence] = {}
        self.axe_results: dict[str, AxeScreenResult] = {}
        self.current_feature = ""

    def begin_feature(self, feature_id: str) -> None:
        self.current_feature = feature_id
        self.features[feature_id] = FeatureEvidence(feature_id)

    def evidence(self) -> FeatureEvidence:
        return self.features[self.current_feature]

    def check(self, condition: bool, label: str) -> None:
        current = self.evidence()
        current.assertions += 1
        if not condition:
            current.failures.append(label)
            raise DriverAssertionError(label)

    def record_assertion(self, label: str) -> None:
        self.evidence().assertions += 1
        self.evidence().notes.append(label)

    def fail(self, label: str) -> None:
        self.evidence().failures.append(label)

    def expect_visible(self, locator: Locator, label: str) -> None:
        try:
            expect(locator).to_be_visible()
        except AssertionError:
            self.evidence().assertions += 1
            self.evidence().failures.append(label)
            raise
        self.record_assertion(label)

    def expect_text(self, locator: Locator, text: str, label: str) -> None:
        try:
            expect(locator).to_contain_text(text)
        except AssertionError:
            self.evidence().assertions += 1
            self.evidence().failures.append(label)
            raise
        self.record_assertion(label)

    def expect_hidden(self, locator: Locator, label: str) -> None:
        try:
            expect(locator).to_be_hidden()
        except AssertionError:
            self.evidence().assertions += 1
            self.evidence().failures.append(label)
            raise
        self.record_assertion(label)

    def screenshot(self, page: Page, shot: Shot) -> str:
        return self.screenshot_for(page, self.current_feature, shot)

    def screenshot_for(self, page: Page, feature_id: str, shot: Shot) -> str:
        directory = self.artifacts_dir / feature_id
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"{shot.slug}-{shot.width}-{shot.theme}.png"
        page.screenshot(path=str(directory / filename), full_page=True)
        relative = f"{feature_id}/{filename}"
        evidence = self.features.setdefault(feature_id, FeatureEvidence(feature_id))
        evidence.screenshots.append(relative)
        return relative

    def capture_variants(self, page: Page, slug: str) -> None:
        self.capture_variants_for(page, self.current_feature, slug)

    def check_no_horizontal_overflow(self, page: Page, slug: str) -> None:
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth"
        )
        self.check(
            isinstance(overflow, int) and overflow <= 1,
            f"horizontal overflow of {overflow}px on {slug} at {page.viewport_size}",
        )

    def capture_variants_for(self, page: Page, feature_id: str, slug: str) -> None:
        self.check_no_horizontal_overflow(page, slug)
        self.screenshot_for(page, feature_id, Shot(slug, 1280, "light"))
        page.set_viewport_size({"width": 768, "height": 1024})
        self.check_no_horizontal_overflow(page, slug)
        self.screenshot_for(page, feature_id, Shot(slug, 768, "light"))
        page.set_viewport_size({"width": 360, "height": 740})
        self.check_no_horizontal_overflow(page, slug)
        self.screenshot_for(page, feature_id, Shot(slug, 360, "light"))
        page.set_viewport_size({"width": 1280, "height": 800})
        toggle = page.locator("[data-theme-toggle]").first
        if toggle.count() > 0:
            toggle.click()
            page.wait_for_function("document.documentElement.dataset.theme === 'dark'")
            self.screenshot_for(page, feature_id, Shot(slug, 1280, "dark"))
            toggle.click()
            page.wait_for_function("document.documentElement.dataset.theme !== 'dark'")

    def run_axe(self, page: Page, screen: str) -> AxeScreenResult:
        if not AXE_SCRIPT.is_file():
            self.check(False, f"axe-core vendor file is missing for {screen}")
        page.add_script_tag(path=str(AXE_SCRIPT))
        raw: object = page.evaluate(AXE_RUN_EXPRESSION)
        result = AxeScreenResult(screen, parse_axe_violations(raw))
        self.axe_results[screen] = result
        self.check(
            result.serious_count == 0,
            f"axe serious/critical violations on {screen}: "
            f"{', '.join(result.serious_rules)}",
        )
        return result

    def axe_serious_total(self) -> int:
        return sum(result.serious_count for result in self.axe_results.values())

    def all_passed(self) -> bool:
        return (
            all(evidence.status == "pass" for evidence in self.features.values())
            and self.axe_serious_total() == 0
        )

    def write_report(self, simulated_now: str) -> Path:
        report = {
            "simulated_now": simulated_now,
            "summary": {
                "features_passed": sum(
                    1
                    for evidence in self.features.values()
                    if evidence.status == "pass"
                ),
                "features_total": len(self.features),
                "axe_screens": len(self.axe_results),
                "axe_serious_or_critical_nodes": self.axe_serious_total(),
            },
            "features": {
                feature_id: {
                    "status": evidence.status,
                    "assertions": evidence.assertions,
                    "screenshots": evidence.screenshots,
                    "notes": evidence.notes,
                    "failures": evidence.failures,
                }
                for feature_id, evidence in self.features.items()
            },
            "axe": {
                screen: {
                    "serious_or_critical_nodes": result.serious_count,
                    "violations": [
                        {
                            "rule": violation.rule_id,
                            "impact": violation.impact,
                            "nodes": violation.node_count,
                            "help": violation.help_text,
                        }
                        for violation in result.violations
                    ],
                }
                for screen, result in self.axe_results.items()
            },
        }
        path = self.artifacts_dir / "report.json"
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return path


def as_mapping(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return cast("dict[str, object]", value)
    return {}


def as_list(value: object) -> list[object]:
    if isinstance(value, list):
        return cast("list[object]", value)
    return []


def as_text(value: object) -> str:
    return value if isinstance(value, str) else ""


def parse_axe_violations(raw: object) -> tuple[AxeViolation, ...]:
    violations: list[AxeViolation] = []
    for entry in as_list(as_mapping(raw).get("violations")):
        item = as_mapping(entry)
        violations.append(
            AxeViolation(
                rule_id=as_text(item.get("id")),
                impact=as_text(item.get("impact")),
                node_count=len(as_list(item.get("nodes"))),
                help_text=as_text(item.get("help")),
            )
        )
    return tuple(violations)
