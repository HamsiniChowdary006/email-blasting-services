import csv
from io import StringIO

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import (
    ImportFailure,
    ImportLimits,
    RawRow,
    RawTable,
)

DELIMITERS = ",;\t|"
FIELD_SIZE_LIMIT = 200_000
SNIFF_SAMPLE_LENGTH = 8192
MAX_COLUMNS = 64


class CsvRecipientReader:
    def read(
        self, data: bytes, limits: ImportLimits
    ) -> Result[RawTable, ImportFailure]:
        if b"\x00" in data:
            return Err(ImportFailure.unreadable())
        text = decode_text(data)
        if not text.strip():
            return Err(ImportFailure.empty_file())
        return parse_csv(text, limits)


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def choose_delimiter(text: str) -> str:
    sample = text[:SNIFF_SAMPLE_LENGTH]
    try:
        return csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        return delimiter_from_header(text)


def delimiter_from_header(text: str) -> str:
    first_line = text.splitlines()[0] if text.splitlines() else ""
    counts = [(first_line.count(delimiter), delimiter) for delimiter in DELIMITERS]
    best_count, best_delimiter = max(counts)
    return best_delimiter if best_count > 0 else ","


def parse_csv(text: str, limits: ImportLimits) -> Result[RawTable, ImportFailure]:
    previous_limit = csv.field_size_limit(FIELD_SIZE_LIMIT)
    try:
        return read_rows(text, limits)
    except csv.Error:
        return Err(ImportFailure.unreadable())
    finally:
        csv.field_size_limit(previous_limit)


def read_rows(text: str, limits: ImportLimits) -> Result[RawTable, ImportFailure]:
    reader = csv.reader(
        StringIO(text, newline=""), delimiter=choose_delimiter(text), strict=True
    )
    headers: tuple[str, ...] | None = None
    rows: list[RawRow] = []
    cell_cap = max(1000, limits.max_field_length + 1)
    for raw_cells in reader:
        cells = capped_cells(raw_cells, cell_cap)
        if cells is None:
            return Err(ImportFailure.unreadable())
        if not any(cell.strip() for cell in cells):
            continue
        if headers is None:
            headers = tuple(cell.strip() for cell in cells)
            continue
        if len(rows) >= limits.max_rows:
            return Err(ImportFailure.too_many_rows())
        rows.append(RawRow(reader.line_num, cells))
    if headers is None:
        return Err(ImportFailure.empty_file())
    return Ok(RawTable(headers, tuple(rows)))


def capped_cells(raw_cells: list[str], cell_cap: int) -> tuple[str, ...] | None:
    if len(raw_cells) > MAX_COLUMNS:
        return None
    return tuple(cell[:cell_cap] for cell in raw_cells)
