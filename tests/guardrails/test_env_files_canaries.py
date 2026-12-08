from pathlib import Path

import pytest
from tools.checks import env_files
from tools.checks.run import CHECKS

from mailer.config import settings_environment_fields


def test_missing_gitignore_patterns_fail_the_environment_check(
    tmp_path: Path,
) -> None:
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")

    failures = env_files.check_gitignore(tmp_path)

    assert failures
    assert any("Add the missing ignore pattern" in failure for failure in failures)


def test_tracked_environment_file_fails_the_environment_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        env_files,
        "git_tracked_paths",
        lambda _root: env_files.TrackedPaths(
            ("secrets/.env.production",),
            outside_repository=False,
            command_failed=False,
        ),
    )

    failures = env_files.check_tracked_env_files(tmp_path)

    assert failures
    assert any("Untrack this environment file" in failure for failure in failures)


def test_tracked_environment_check_skips_non_git_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        env_files,
        "git_tracked_paths",
        lambda _root: env_files.TrackedPaths(
            (),
            outside_repository=True,
            command_failed=False,
        ),
    )

    assert env_files.check_tracked_env_files(tmp_path) == []


def test_env_example_names_must_match_settings_fields(tmp_path: Path) -> None:
    variables = [name for name, _ in settings_environment_fields()]
    (tmp_path / ".env.example").write_text(
        "\n".join(f"{name}=value" for name in variables[:-1] + ["UNKNOWN_SETTING"])
        + "\n",
        encoding="utf-8",
    )

    failures = env_files.check_env_example(tmp_path)

    assert failures
    assert any("Match .env.example names" in failure for failure in failures)


def test_environment_file_check_is_registered() -> None:
    assert env_files.check in CHECKS
