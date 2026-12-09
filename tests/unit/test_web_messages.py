from mailer.domain.import_types import SkippedRow, SkipReason
from mailer.web import messages


def test_paused_notice_does_not_repeat_the_paused_banner() -> None:
    assert messages.NOTICES["paused"] != messages.PAUSED_BANNER
    assert "resume" in messages.PAUSED_BANNER


def test_skipped_summary_uses_singular_labels_for_one_row() -> None:
    skipped = (
        SkippedRow(2, "bad-address", SkipReason.INVALID_EMAIL, "missing_at"),
        SkippedRow(3, "jane@example.com", SkipReason.DUPLICATE, "jane@example.com"),
    )
    assert (
        messages.skipped_summary(skipped)
        == "2 skipped: 1 invalid address, 1 duplicate."
    )


def test_skipped_summary_uses_plural_labels_for_many_rows() -> None:
    skipped = (
        SkippedRow(2, "bad-address", SkipReason.INVALID_EMAIL, "missing_at"),
        SkippedRow(3, "also-bad", SkipReason.INVALID_EMAIL, "missing_at"),
    )
    assert messages.skipped_summary(skipped) == "2 skipped: 2 invalid addresses."
