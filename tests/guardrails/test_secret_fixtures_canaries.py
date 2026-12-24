from pathlib import Path

from tools.checks import secret_fixtures
from tools.checks.run import CHECKS


def test_high_entropy_secret_fixture_fails_the_check() -> None:
    source = "SERVICE_APP_SECRET = " + repr("Ab3" + "xY9" * 10) + "\n"

    failures = secret_fixtures.check_source(source, "tests/example.py")

    assert failures
    assert "obviously fake" in failures[0]


def test_secret_named_literal_fails_even_at_lower_entropy() -> None:
    source = "ADMIN_TOKEN = " + repr("qwertyuiopasdfgh") + "\n"

    failures = secret_fixtures.check_source(source, "tests/example.py")

    assert failures


def test_clearly_fake_fixtures_pass() -> None:
    source = (
        'SERVICE_APP_SECRET = "correct horse battery staple extra words"\n'
        'SERVICE_OTP_API_KEY = "re_test_key"\n'
        'PLACEHOLDER = "test-secret-" + "x" * 24\n'
    )

    assert secret_fixtures.check_source(source, "tests/example.py") == []


def test_long_hyphenated_fake_fixture_still_fails_the_check() -> None:
    source = "FAKE_API_KEY = " + repr("fake-" + "hyphenated-phrase-" * 2) + "\n"

    failures = secret_fixtures.check_source(source, "tests/example.py")

    assert failures


def test_spaceless_fake_phrase_secret_fixture_fails_the_check() -> None:
    source = "FAKE_WEBHOOK_SECRET = " + repr("fake" + "webhooksecret") + "\n"

    failures = secret_fixtures.check_source(source, "tests/example.py")

    assert failures


def test_high_entropy_dict_entry_fails_the_check() -> None:
    source = 'VALUES = {"SERVICE_APP_SECRET": ' + repr("Ab3" + "xY9" * 10) + "}\n"

    failures = secret_fixtures.check_source(source, "tests/example.py")

    assert failures
    assert "obviously fake" in failures[0]


def test_secret_fixtures_check_is_registered() -> None:
    assert secret_fixtures.check in CHECKS


def test_check_scans_python_files_under_root(tmp_path: Path) -> None:
    package = tmp_path / "tests"
    package.mkdir()
    (package / "test_example.py").write_text(
        "API_KEY = " + repr("Zk8" + "mQ2" * 10) + "\n", encoding="utf-8"
    )

    failures = secret_fixtures.check(tmp_path)

    assert failures
