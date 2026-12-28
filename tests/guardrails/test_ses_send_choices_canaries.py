from pathlib import Path

from tools.checks.ses_send_choices import inspect_source


def test_missing_send_now_choice_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "src/mailer/web/templates/step2.html"
    path.parent.mkdir(parents=True)
    path.write_text("/schedule/confirm schedule_button", encoding="utf-8")

    failures = inspect_source(path, tmp_path)

    assert any("/send-now/confirm" in failure for failure in failures)


def test_from_address_condition_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "src/mailer/domain/ses_setup.py"
    path.parent.mkdir(parents=True)
    path.write_text(
        "ses:SendEmail ses:SendRawEmail :identity/* "
        ":configuration-set/* ses:FromAddress",
        encoding="utf-8",
    )

    failures = inspect_source(path, tmp_path)

    assert any("forbidden ses:FromAddress" in failure for failure in failures)
