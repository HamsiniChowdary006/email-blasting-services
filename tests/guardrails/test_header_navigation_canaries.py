from pathlib import Path

from tools.checks import header_navigation
from tools.checks.run import CHECKS

GOOD_HEADER = (
    '<header class="sidebar"><a class="brand">Claims Mailer</a>'
    '<nav class="primary-nav" aria-label="Main"></nav>'
    '<div class="utilities">'
    '<button class="utility-button" type="button">Dark mode</button>'
    "</div></header>\n"
)


def write_header(root: Path, html: str) -> None:
    path = root / "src/mailer/web/templates/base.html"
    path.parent.mkdir(parents=True)
    path.write_text(html, encoding="utf-8")


def test_header_navigation_check_is_registered() -> None:
    assert header_navigation.check in CHECKS


def test_sidebar_header_passes(tmp_path: Path) -> None:
    write_header(tmp_path, GOOD_HEADER)

    assert header_navigation.check(tmp_path) == []


def test_step_headline_fails(tmp_path: Path) -> None:
    write_header(
        tmp_path,
        GOOD_HEADER + '<nav class="steps">1 Template &amp; list &rarr;</nav>\n',
    )

    failures = header_navigation.check(tmp_path)

    assert any("numbered step headline" in failure for failure in failures)


def test_menu_row_fails(tmp_path: Path) -> None:
    write_header(tmp_path, GOOD_HEADER + '<div class="menu"></div>\n')

    failures = header_navigation.check(tmp_path)

    assert any("undifferentiated menu row" in failure for failure in failures)


def test_topbar_only_header_fails(tmp_path: Path) -> None:
    write_header(
        tmp_path,
        GOOD_HEADER.replace('class="sidebar"', 'class="topbar"'),
    )

    failures = header_navigation.check(tmp_path)

    assert any("grouped sidebar" in failure for failure in failures)
