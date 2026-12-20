from pathlib import Path

from tools.checks import light_default_theme
from tools.checks.run import CHECKS


def write_stylesheet(root: Path, css: str) -> None:
    path = root / "src/mailer/web/static/app.css"
    path.parent.mkdir(parents=True)
    path.write_text(css, encoding="utf-8")


def test_light_default_theme_check_is_registered() -> None:
    assert light_default_theme.check in CHECKS


def test_opt_in_dark_theme_passes(tmp_path: Path) -> None:
    write_stylesheet(tmp_path, ':root[data-theme="dark"] { --bg: #0d1430; }\n')

    assert light_default_theme.check(tmp_path) == []


def test_os_dark_default_fails(tmp_path: Path) -> None:
    write_stylesheet(
        tmp_path,
        "@media (prefers-color-scheme: dark) { :root { --bg: #0d1430; } }\n",
    )

    failures = light_default_theme.check(tmp_path)

    assert any("light color-block theme is the default" in f for f in failures)
