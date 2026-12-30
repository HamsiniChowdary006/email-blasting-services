from collections.abc import Iterable
from datetime import date, datetime, time
from io import BytesIO
from typing import Protocol, cast
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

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


MAX_ARCHIVE_ENTRIES = 200
MAX_UNCOMPRESSED_BYTES = 32 * 1024 * 1024
MAX_COLUMNS = 64
MAX_SCANNED_SLACK_ROWS = 1000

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
        if archive_too_large(data):
            return Err(ImportFailure.unreadable())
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
        scanned = scanned_cells(index, sheet_row, limits, cell_cap)
        if isinstance(scanned, Err):
            return scanned
        cells = scanned.value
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


def scanned_cells(
    index: int,
    sheet_row: tuple[object, ...],
    limits: ImportLimits,
    cell_cap: int,
) -> Result[tuple[str, ...], ImportFailure]:
    if index >= limits.max_rows + MAX_SCANNED_SLACK_ROWS:
        return Err(ImportFailure.too_many_rows())
    if len(sheet_row) > MAX_COLUMNS:
        return Err(ImportFailure.unreadable())
    return Ok(tuple(cell_text(value)[:cell_cap] for value in sheet_row))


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


def archive_too_large(data: bytes) -> bool:
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
    except BadZipFile:
        return False
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        return True
    return sum(entry.file_size for entry in entries) > MAX_UNCOMPRESSED_BYTES
