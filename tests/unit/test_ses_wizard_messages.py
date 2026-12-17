from mailer.domain.ses_wizard_assessment import DETAIL_KEYS
from mailer.web import messages_ses_wizard


def test_every_assessment_detail_has_plain_language_copy() -> None:
    for detail in DETAIL_KEYS:
        headline, fix = messages_ses_wizard.step_copy(detail)
        assert headline.strip(), detail
        assert fix.strip(), detail
        assert detail not in headline


def test_unknown_detail_falls_back_to_generic_fix() -> None:
    headline, fix = messages_ses_wizard.step_copy("some_future_detail")

    assert "Check" in headline
    assert fix.strip()
