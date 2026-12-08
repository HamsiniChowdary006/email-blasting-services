from collections.abc import Sequence
from datetime import datetime, timezone

from tests.fakes.files import FakeRecipientFileReader
from tests.fakes.repositories import FakeSuppressionRepository

from mailer.application.importing import import_recipients
from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import (
    ImportFailure,
    ImportFileErrorKind,
    ImportLimits,
    ImportReport,
    ImportRequest,
    RawRow,
    RawTable,
    SkipReason,
)
from mailer.domain.ports import RecipientFileReaders
from mailer.domain.records import ListType, SuppressionReason
from mailer.domain.values import email_address

HEADERS = ("email", "first_name", "last_name", "company", "list_type")
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
MAX_VALID_ROWS = 500
FIRST_DATA_ROW = 2
SECOND_DATA_ROW = 3


def make_table(
    rows: Sequence[tuple[str, ...]], headers: tuple[str, ...] = HEADERS
) -> RawTable:
    return RawTable(
        headers, tuple(RawRow(index + 2, row) for index, row in enumerate(rows))
    )


def run_import(
    table: RawTable,
    suppressions: FakeSuppressionRepository | None = None,
    limits: ImportLimits | None = None,
    filename: str = "list.csv",
) -> Result[ImportReport, ImportFailure]:
    reader = FakeRecipientFileReader(table)
    readers = RecipientFileReaders(reader, reader)
    request = ImportRequest(filename, b"data", limits or ImportLimits())
    return import_recipients(
        request, readers, suppressions or FakeSuppressionRepository()
    )


def kept_emails(result: Result[ImportReport, ImportFailure]) -> list[str]:
    assert isinstance(result, Ok)
    return [row.email.value for row in result.value.kept]


def test_valid_rows_are_kept_and_normalized() -> None:
    result = run_import(
        make_table(
            [
                ("  Jane@Example.COM ", " Jane ", "Doe", "Acme", ""),
                ("bob@example.org", "Bob", "", "", "opt_in"),
            ]
        )
    )
    assert kept_emails(result) == ["jane@example.com", "bob@example.org"]
    assert isinstance(result, Ok)
    first, second = result.value.kept
    assert first.first_name == "Jane"
    assert first.list_type is ListType.COLD
    assert second.list_type is ListType.OPT_IN
    assert result.value.count_kept(ListType.COLD) == 1
    assert result.value.count_kept(ListType.OPT_IN) == 1
    assert result.value.total_rows == SECOND_DATA_ROW - 1


def test_header_names_are_normalized() -> None:
    result = run_import(
        make_table(
            [("jane@example.com", "Jane")],
            headers=(" Email ", "First Name"),
        )
    )
    assert kept_emails(result) == ["jane@example.com"]
    assert isinstance(result, Ok)
    assert result.value.kept[0].first_name == "Jane"


def test_invalid_email_is_skipped() -> None:
    result = run_import(make_table([("not-an-email", "A", "", "", "")]))
    assert isinstance(result, Ok)
    assert result.value.kept == ()
    assert result.value.skipped[0].reason is SkipReason.INVALID_EMAIL
    assert result.value.skipped[0].row_number == FIRST_DATA_ROW


def test_empty_email_is_skipped_as_invalid() -> None:
    result = run_import(make_table([("", "A", "", "", "")]))
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.INVALID_EMAIL


def test_duplicate_email_is_skipped_case_insensitively() -> None:
    result = run_import(
        make_table(
            [
                ("jane@example.com", "Jane", "", "", ""),
                ("JANE@example.com", "Janet", "", "", ""),
            ]
        )
    )
    assert kept_emails(result) == ["jane@example.com"]
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.DUPLICATE
    assert result.value.skipped[0].row_number == SECOND_DATA_ROW


def test_suppressed_email_is_skipped() -> None:
    suppressions = FakeSuppressionRepository()
    address = email_address("gone@example.com")
    assert isinstance(address, Ok)
    suppressions.add(address.value, SuppressionReason.UNSUBSCRIBED, NOW, None)
    result = run_import(
        make_table(
            [
                ("gone@example.com", "G", "", "", ""),
                ("kept@example.com", "K", "", "", ""),
            ]
        ),
        suppressions,
    )
    assert kept_emails(result) == ["kept@example.com"]
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.SUPPRESSED


def test_invalid_list_type_is_skipped() -> None:
    result = run_import(make_table([("jane@example.com", "J", "", "", "warm")]))
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.INVALID_LIST_TYPE


def test_list_type_variants_are_accepted() -> None:
    result = run_import(
        make_table(
            [
                ("a@example.com", "", "", "", "OPT-IN"),
                ("b@example.com", "", "", "", "opt in"),
                ("c@example.com", "", "", "", "Cold"),
            ]
        )
    )
    assert isinstance(result, Ok)
    assert [row.list_type for row in result.value.kept] == [
        ListType.OPT_IN,
        ListType.OPT_IN,
        ListType.COLD,
    ]


def test_field_too_long_is_skipped() -> None:
    result = run_import(make_table([("jane@example.com", "x" * 201, "", "", "")]))
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.FIELD_TOO_LONG


def test_malformed_row_with_extra_cells_is_skipped() -> None:
    result = run_import(make_table([("jane@example.com", "Jane", "", "", "", "extra")]))
    assert isinstance(result, Ok)
    assert result.value.skipped[0].reason is SkipReason.MALFORMED_ROW


def test_blank_rows_are_ignored() -> None:
    result = run_import(
        make_table([("", "", "", "", ""), ("jane@example.com", "", "", "", "")])
    )
    assert kept_emails(result) == ["jane@example.com"]
    assert isinstance(result, Ok)
    assert result.value.total_rows == 1
    assert result.value.skipped == ()


def test_formula_cells_are_neutralized() -> None:
    result = run_import(
        make_table(
            [
                ("a@example.com", "=2+2", "", "", ""),
                ("b@example.com", "+cmd", "", "", ""),
                ("c@example.com", "-cmd", "", "", ""),
                ("d@example.com", "@cmd", "", "=SUM(A1:A2)", ""),
            ]
        )
    )
    assert isinstance(result, Ok)
    names = [row.first_name for row in result.value.kept]
    assert names == ["'=2+2", "'+cmd", "'-cmd", "'@cmd"]
    assert result.value.kept[3].company == "'=SUM(A1:A2)"


def test_control_characters_are_removed_from_fields() -> None:
    result = run_import(
        make_table([("jane@example.com", "Ja\r\nne", "", "Ac\tme", "")])
    )
    assert isinstance(result, Ok)
    assert result.value.kept[0].first_name == "Ja ne"
    assert result.value.kept[0].company == "Ac me"


def test_more_than_500_valid_rows_rejects_the_file() -> None:
    rows = [(f"user{index}@example.com", "", "", "", "") for index in range(501)]
    result = run_import(make_table(rows))
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.TOO_MANY_VALID_ROWS
    assert result.error.valid_count == MAX_VALID_ROWS + 1


def test_exactly_500_valid_rows_are_kept() -> None:
    rows = [(f"user{index}@example.com", "", "", "", "") for index in range(500)]
    result = run_import(make_table(rows))
    assert isinstance(result, Ok)
    assert len(result.value.kept) == MAX_VALID_ROWS


def test_invalid_rows_do_not_count_toward_the_500_limit() -> None:
    rows = [(f"user{index}@example.com", "", "", "", "") for index in range(500)]
    rows.append(("bad", "", "", "", ""))
    result = run_import(make_table(rows))
    assert isinstance(result, Ok)
    assert len(result.value.kept) == MAX_VALID_ROWS
    assert result.value.count_skipped(SkipReason.INVALID_EMAIL) == 1


def test_missing_email_column_names_what_was_found() -> None:
    result = run_import(make_table([("Jane",)], headers=("name", "company")))
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.MISSING_EMAIL_COLUMN
    assert result.error.found_headers == ("name", "company")


def test_duplicate_header_is_rejected() -> None:
    result = run_import(
        make_table(
            [("jane@example.com", "other@example.com")],
            headers=("email", "Email"),
        )
    )
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.DUPLICATE_HEADER


def test_unsupported_format_is_rejected() -> None:
    result = run_import(make_table([]), filename="list.txt")
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.UNSUPPORTED_FORMAT


def test_file_too_large_is_rejected() -> None:
    limits = ImportLimits(max_file_bytes=3)
    result = run_import(make_table([]), limits=limits)
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.FILE_TOO_LARGE


def test_too_many_rows_is_rejected() -> None:
    rows = [("a@example.com", "", "", "", ""), ("b@example.com", "", "", "", "")]
    result = run_import(make_table(rows), limits=ImportLimits(max_rows=1))
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.TOO_MANY_ROWS
