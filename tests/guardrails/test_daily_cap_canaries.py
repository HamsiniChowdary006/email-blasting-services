from pathlib import Path

from tools.checks import daily_cap
from tools.checks.run import CHECKS


def write_sources(root: Path, max_cap: int, default_cap: int, ramp: str) -> None:
    domain = root / "src/mailer/domain"
    domain.mkdir(parents=True)
    (domain / "user_config.py").write_text(
        f"MAX_DAILY_CAP = {max_cap}\n", encoding="utf-8"
    )
    (root / "src/mailer/config.py").write_text(
        "class Settings:\n"
        f"    daily_cap: int = {default_cap}\n"
        f"    ramp_caps: tuple[int, ...] = {ramp}\n",
        encoding="utf-8",
    )


def test_daily_cap_check_is_registered() -> None:
    assert daily_cap.check in CHECKS


def test_approved_daily_cap_passes(tmp_path: Path) -> None:
    write_sources(tmp_path, 300, 300, "(50, 100, 300)")

    assert daily_cap.check(tmp_path) == []


def test_raised_max_daily_cap_fails(tmp_path: Path) -> None:
    write_sources(tmp_path, 500, 300, "(50, 100, 300)")

    failures = daily_cap.check(tmp_path)

    assert any("MAX_DAILY_CAP" in failure for failure in failures)


def test_raised_default_daily_cap_fails(tmp_path: Path) -> None:
    write_sources(tmp_path, 300, 500, "(50, 100, 300)")

    failures = daily_cap.check(tmp_path)

    assert any("daily_cap default" in failure for failure in failures)


def test_ramp_above_daily_cap_fails(tmp_path: Path) -> None:
    write_sources(tmp_path, 300, 300, "(50, 400)")

    failures = daily_cap.check(tmp_path)

    assert any("ramp_caps" in failure for failure in failures)
