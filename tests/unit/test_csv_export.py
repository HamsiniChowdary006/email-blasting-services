from datetime import UTC, datetime

from mailer.domain.import_types import SkippedRow, SkipReason
from mailer.domain.records import Suppression, SuppressionReason
from mailer.domain.values import EmailAddress
from mailer.infra.files.csv_export import CsvExporter

CREATED = datetime(2026, 12, 8, 12, 30, tzinfo=UTC)


def test_suppression_csv_has_email_reason_and_date_columns() -> None:
    exporter = CsvExporter()
    rows = (
        Suppression(
            EmailAddress("jane@example.com"),
            SuppressionReason.UNSUBSCRIBED,
            CREATED,
            None,
        ),
        Suppression(
            EmailAddress("bob@example.org"),
            SuppressionReason.MANUAL,
            CREATED,
            None,
        ),
    )

    assert exporter.suppression_csv(rows) == (
        "email,reason,date\n"
        "jane@example.com,unsubscribed,2026-12-08\n"
        "bob@example.org,manual,2026-12-08\n"
    )


def test_suppression_csv_with_no_rows_is_header_only() -> None:
    assert CsvExporter().suppression_csv(()) == "email,reason,date\n"


def test_skipped_csv_quotes_cells_with_commas_and_quotes() -> None:
    exporter = CsvExporter()
    rows = (
        SkippedRow(2, "bad", SkipReason.INVALID_EMAIL, "missing_at"),
        SkippedRow(3, "a@example.com", SkipReason.INVALID_LIST_TYPE, 'warm, "hot"'),
    )

    assert exporter.skipped_csv(rows) == (
        "row,email,reason,detail\n"
        "2,bad,invalid_email,missing_at\n"
        '3,a@example.com,invalid_list_type,"warm, ""hot"""\n'
    )


def test_skipped_csv_neutralizes_formula_cells() -> None:
    exporter = CsvExporter()
    rows = (
        SkippedRow(2, "=cmd@example.com", SkipReason.INVALID_LIST_TYPE, "=2+2"),
        SkippedRow(3, "b@example.com", SkipReason.INVALID_LIST_TYPE, "+cmd"),
        SkippedRow(4, "c@example.com", SkipReason.INVALID_LIST_TYPE, "@cmd"),
        SkippedRow(5, "d@example.com", SkipReason.INVALID_LIST_TYPE, "-cmd"),
    )

    text = exporter.skipped_csv(rows)

    assert "'=cmd@example.com" in text
    assert "'=2+2" in text
    assert "'+cmd" in text
    assert "'@cmd" in text
    assert "'-cmd" in text


def test_skipped_csv_preserves_import_neutralization_prefix() -> None:
    exporter = CsvExporter()
    rows = (SkippedRow(2, "a@example.com", SkipReason.INVALID_LIST_TYPE, "'=2+2"),)

    assert "'=2+2" in exporter.skipped_csv(rows)
    assert "''=2+2" not in exporter.skipped_csv(rows)


def test_suppression_csv_neutralizes_formula_addresses() -> None:
    exporter = CsvExporter()
    rows = (
        Suppression(
            EmailAddress("=x@example.com"),
            SuppressionReason.MANUAL,
            CREATED,
            None,
        ),
    )

    assert "'=x@example.com,manual,2026-12-08" in exporter.suppression_csv(rows)


def test_example_csv_has_header_and_two_sample_rows() -> None:
    assert CsvExporter().example_csv() == (
        "email,first_name,last_name,company,list_type\n"
        "jane@example.com,Jane,Doe,Acme,cold\n"
        "bob@example.com,Bob,Smith,Globex,opt_in\n"
    )
