from collections.abc import Iterable
from datetime import date, datetime, time
from io import BytesIO
from typing import Protocol, cast
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook  # type: ignore[import-untyped]
from openpyxl.utils import exceptions  # type: ignore[import-untyped]

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import (
    ImportFailure,
    ImportLimits,
    RawRow,
    RawTable,
)


class SheetLike(Protocol):
    def iter_rows(self, values_only: bool) -> Iterable[tuple[object, ...]]: ...


class WorkbookLike(Protocol):
    active: SheetLike | None

    def close(self) -> None: ...


UNREADABLE_ERRORS = (
    exceptions.InvalidFileException,
    BadZipFile,
    OSError,
    ValueError,
    KeyError,
    ParseError,
)


class XlsxRecipientReader:
    def read(
        self, data: bytes, limits: ImportLimits
    ) -> Result[RawTable, ImportFailure]:
        try:
            return read_workbook(data, limits)
        except UNREADABLE_ERRORS:
            return Err(ImportFailure.unreadable())


def read_workbook(data: bytes, limits: ImportLimits) -> Result[RawTable, ImportFailure]:
    workbook = cast(
        WorkbookLike,
        load_workbook(BytesIO(data), read_only=True, data_only=False),
    )
    try:
        sheet = workbook.active
        if sheet is None:
            return Err(ImportFailure.empty_file())
        return table_from_rows(sheet.iter_rows(values_only=True), limits)
    finally:
        workbook.close()


def table_from_rows(
    sheet_rows: Iterable[tuple[object, ...]], limits: ImportLimits
) -> Result[RawTable, ImportFailure]:
    headers: tuple[str, ...] | None = None
    rows: list[RawRow] = []
    cell_cap = max(1000, limits.max_field_length + 1)
    for index, sheet_row in enumerate(sheet_rows):
        cells = tuple(cell_text(value)[:cell_cap] for value in sheet_row)
        if not any(cell.strip() for cell in cells):
            continue
        if headers is None:
            headers = tuple(cell.strip() for cell in cells)
            continue
        if len(rows) >= limits.max_rows:
            return Err(ImportFailure.too_many_rows())
        rows.append(RawRow(index + 1, cells))
    if headers is None:
        return Err(ImportFailure.empty_file())
    return Ok(RawTable(headers, tuple(rows)))


def cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
