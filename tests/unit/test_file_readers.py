from io import BytesIO

from openpyxl import Workbook  # type: ignore[import-untyped]
from tests.fakes.repositories import FakeSuppressionRepository

from mailer.application.importing import import_recipients
from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import (
    ImportFailure,
    ImportFileErrorKind,
    ImportLimits,
    ImportRequest,
    RawTable,
)
from mailer.domain.ports import RecipientFileReaders
from mailer.infra.files.csv_reader import CsvRecipientReader
from mailer.infra.files.xlsx_reader import XlsxRecipientReader

LIMITS = ImportLimits()
FIRST_DATA_ROW = 2


def read_csv(data: bytes) -> Result[RawTable, ImportFailure]:
    return CsvRecipientReader().read(data, LIMITS)


def make_xlsx(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_csv_comma_delimited() -> None:
    result = read_csv(b"email,first_name\njane@example.com,Jane\n")
    assert isinstance(result, Ok)
    assert result.value.headers == ("email", "first_name")
    assert result.value.rows[0].cells == ("jane@example.com", "Jane")
    assert result.value.rows[0].number == FIRST_DATA_ROW


def test_csv_semicolon_delimited() -> None:
    result = read_csv(b"email;first_name\njane@example.com;Jane\n")
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells == ("jane@example.com", "Jane")


def test_csv_tab_delimited() -> None:
    result = read_csv(b"email\tfirst_name\njane@example.com\tJane\n")
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells == ("jane@example.com", "Jane")


def test_csv_utf8_bom_is_stripped() -> None:
    result = read_csv("﻿email\njane@example.com\n".encode("utf-8"))
    assert isinstance(result, Ok)
    assert result.value.headers == ("email",)


def test_csv_cp1252_encoding_is_decoded() -> None:
    data = "email,first_name\nrenee@example.com,Renée\n".encode("cp1252")
    result = read_csv(data)
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells[1] == "Renée"


def test_csv_quoted_field_with_comma_and_newline() -> None:
    result = read_csv(b'email,company\njane@example.com,"Acme, Inc.\nHQ"\n')
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells[1] == "Acme, Inc.\nHQ"


def test_csv_empty_file_is_rejected() -> None:
    result = read_csv(b"")
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.EMPTY_FILE


def test_csv_nul_byte_is_unreadable() -> None:
    result = read_csv(b"email\njane\x00@example.com\n")
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.UNREADABLE


def test_csv_unbalanced_quote_is_unreadable() -> None:
    result = CsvRecipientReader().read(b'email,first_name\n",Name\n', ImportLimits())

    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.UNREADABLE


def test_csv_row_cap_is_enforced() -> None:
    result = CsvRecipientReader().read(
        b"email\na@example.com\nb@example.com\n", ImportLimits(max_rows=1)
    )
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.TOO_MANY_ROWS


def test_xlsx_basic_rows() -> None:
    data = make_xlsx(
        [
            ["email", "first_name"],
            ["jane@example.com", "Jane"],
            ["bob@example.org", None],
        ]
    )
    result = XlsxRecipientReader().read(data, LIMITS)
    assert isinstance(result, Ok)
    assert result.value.headers == ("email", "first_name")
    assert result.value.rows[0].cells == ("jane@example.com", "Jane")
    assert result.value.rows[1].cells == ("bob@example.org", "")


def test_xlsx_formula_cell_is_read_as_text() -> None:
    data = make_xlsx([["email", "company"], ["jane@example.com", "=SUM(A1:A2)"]])
    result = XlsxRecipientReader().read(data, LIMITS)
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells[1] == "=SUM(A1:A2)"


def test_xlsx_numeric_cell_is_text() -> None:
    data = make_xlsx([["email", "company"], ["jane@example.com", 42]])
    result = XlsxRecipientReader().read(data, LIMITS)
    assert isinstance(result, Ok)
    assert result.value.rows[0].cells[1] == "42"


def test_xlsx_garbage_is_unreadable() -> None:
    result = XlsxRecipientReader().read(b"not a workbook", LIMITS)
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.UNREADABLE


def test_xlsx_row_cap_is_enforced() -> None:
    data = make_xlsx([["email"], ["a@example.com"], ["b@example.com"]])
    result = XlsxRecipientReader().read(data, ImportLimits(max_rows=1))
    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.TOO_MANY_ROWS


def test_import_end_to_end_csv() -> None:
    readers = RecipientFileReaders(CsvRecipientReader(), XlsxRecipientReader())
    request = ImportRequest(
        "list.csv", b"email,first_name\njane@example.com,Jane\nbad,Bad\n", LIMITS
    )
    result = import_recipients(request, readers, FakeSuppressionRepository())
    assert isinstance(result, Ok)
    assert [row.email.value for row in result.value.kept] == ["jane@example.com"]
    assert len(result.value.skipped) == 1


def test_import_end_to_end_xlsx_formula_is_neutralized() -> None:
    readers = RecipientFileReaders(CsvRecipientReader(), XlsxRecipientReader())
    data = make_xlsx([["email", "company"], ["jane@example.com", "=SUM(A1:A2)"]])
    request = ImportRequest("list.xlsx", data, LIMITS)
    result = import_recipients(request, readers, FakeSuppressionRepository())
    assert isinstance(result, Ok)
    assert result.value.kept[0].company == "'=SUM(A1:A2)"
