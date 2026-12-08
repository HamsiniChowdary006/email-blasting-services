from dataclasses import dataclass

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import (
    ImportFailure,
    ImportFileErrorKind,
    ImportLimits,
    ImportReport,
    ImportRequest,
    RawRow,
    RawTable,
    SkippedRow,
    SkipReason,
)
from mailer.domain.ports import (
    RecipientFileReader,
    RecipientFileReaders,
    SuppressionRepository,
)
from mailer.domain.records import ListType, NewRecipient
from mailer.domain.values import EmailAddress, email_address

EMAIL_COLUMN = "email"
TEXT_COLUMNS = ("first_name", "last_name", "company")
FORMULA_PREFIXES = ("=", "+", "-", "@")
SPACE_CODE = 32
DELETE_CODE = 127
LIST_TYPE_ALIASES = {
    "cold": ListType.COLD,
    "opt_in": ListType.OPT_IN,
    "opt-in": ListType.OPT_IN,
    "opt in": ListType.OPT_IN,
    "optin": ListType.OPT_IN,
}


@dataclass(frozen=True)
class Candidate:
    row_number: int
    recipient: NewRecipient


@dataclass(frozen=True)
class ClassifiedRows:
    candidates: tuple[Candidate, ...]
    skipped: tuple[SkippedRow, ...]
    total_rows: int


def import_recipients(
    request: ImportRequest,
    readers: RecipientFileReaders,
    suppressions: SuppressionRepository,
) -> Result[ImportReport, ImportFailure]:
    if len(request.data) > request.limits.max_file_bytes:
        return Err(ImportFailure(ImportFileErrorKind.FILE_TOO_LARGE))
    reader = reader_for(request.filename, readers)
    if reader is None:
        return Err(ImportFailure(ImportFileErrorKind.UNSUPPORTED_FORMAT))
    table_result = reader.read(request.data, request.limits)
    if isinstance(table_result, Err):
        return table_result
    return build_report(table_result.value, request.limits, suppressions)


def reader_for(
    filename: str, readers: RecipientFileReaders
) -> RecipientFileReader | None:
    lowered = filename.lower()
    if lowered.endswith(".csv"):
        return readers.csv
    if lowered.endswith(".xlsx"):
        return readers.xlsx
    return None


def build_report(
    table: RawTable,
    limits: ImportLimits,
    suppressions: SuppressionRepository,
) -> Result[ImportReport, ImportFailure]:
    columns_result = column_indexes(table)
    if isinstance(columns_result, Err):
        return columns_result
    classified = classify_rows(table, columns_result.value, limits)
    return apply_suppression(classified, limits, suppressions)


def normalize_header(header: str) -> str:
    return "_".join(header.strip().lower().replace("-", " ").split())


def column_indexes(
    table: RawTable,
) -> Result[dict[str, int], ImportFailure]:
    indexes: dict[str, int] = {}
    for index, header in enumerate(table.headers):
        name = normalize_header(header)
        if not name:
            continue
        if name in indexes:
            return Err(ImportFailure(ImportFileErrorKind.DUPLICATE_HEADER))
        indexes[name] = index
    if EMAIL_COLUMN not in indexes:
        found = tuple(
            normalize_header(header) for header in table.headers if header.strip()
        )
        return Err(
            ImportFailure(ImportFileErrorKind.MISSING_EMAIL_COLUMN, found_headers=found)
        )
    return Ok(indexes)


def cell_value(row: RawRow, indexes: dict[str, int], column: str) -> str:
    index = indexes.get(column)
    if index is None or index >= len(row.cells):
        return ""
    return row.cells[index]


def classify_rows(
    table: RawTable, indexes: dict[str, int], limits: ImportLimits
) -> ClassifiedRows:
    candidates: list[Candidate] = []
    skipped: list[SkippedRow] = []
    seen: set[EmailAddress] = set()
    total_rows = 0
    for row in table.rows:
        if not any(cell.strip() for cell in row.cells):
            continue
        total_rows += 1
        outcome = classify_row(row, indexes, limits, seen, len(table.headers))
        if isinstance(outcome, Candidate):
            candidates.append(outcome)
        else:
            skipped.append(outcome)
    return ClassifiedRows(tuple(candidates), tuple(skipped), total_rows)


def classify_row(
    row: RawRow,
    indexes: dict[str, int],
    limits: ImportLimits,
    seen: set[EmailAddress],
    header_count: int,
) -> Candidate | SkippedRow:
    email_text = cell_value(row, indexes, EMAIL_COLUMN).strip()
    malformed = malformed_skip(row, header_count, email_text)
    if malformed is not None:
        return malformed
    fields = cleaned_fields(row, indexes)
    too_long = too_long_skip(row, email_text, fields, limits)
    if too_long is not None:
        return too_long
    return candidate_or_skip(row, email_text, fields, seen)


def malformed_skip(
    row: RawRow, header_count: int, email_text: str
) -> SkippedRow | None:
    extra = row.cells[header_count:]
    if any(cell.strip() for cell in extra):
        return SkippedRow(
            row.number, email_text, SkipReason.MALFORMED_ROW, "extra_cells"
        )
    return None


def cleaned_fields(row: RawRow, indexes: dict[str, int]) -> dict[str, str]:
    fields = {
        column: clean_field(cell_value(row, indexes, column)) for column in TEXT_COLUMNS
    }
    fields["list_type"] = cell_value(row, indexes, "list_type").strip()
    return fields


def too_long_skip(
    row: RawRow, email_text: str, fields: dict[str, str], limits: ImportLimits
) -> SkippedRow | None:
    for column in TEXT_COLUMNS + ("list_type",):
        if len(fields[column]) > limits.max_field_length:
            return SkippedRow(row.number, email_text, SkipReason.FIELD_TOO_LONG, column)
    return None


def candidate_or_skip(
    row: RawRow, email_text: str, fields: dict[str, str], seen: set[EmailAddress]
) -> Candidate | SkippedRow:
    address_result = email_address(email_text)
    if isinstance(address_result, Err):
        return SkippedRow(
            row.number, email_text, SkipReason.INVALID_EMAIL, address_result.error.value
        )
    list_type = parse_list_type(fields["list_type"])
    if list_type is None:
        return SkippedRow(
            row.number, email_text, SkipReason.INVALID_LIST_TYPE, fields["list_type"]
        )
    address = address_result.value
    if address in seen:
        return SkippedRow(row.number, email_text, SkipReason.DUPLICATE, address.value)
    seen.add(address)
    recipient = NewRecipient(
        address,
        list_type,
        fields["first_name"],
        fields["last_name"],
        fields["company"],
    )
    return Candidate(row.number, recipient)


def parse_list_type(raw_value: str) -> ListType | None:
    if not raw_value:
        return ListType.COLD
    return LIST_TYPE_ALIASES.get(raw_value.lower())


def clean_field(raw_value: str) -> str:
    without_controls = "".join(
        character
        if ord(character) >= SPACE_CODE and ord(character) != DELETE_CODE
        else " "
        for character in raw_value
    )
    cleaned = " ".join(without_controls.split())
    if cleaned.startswith(FORMULA_PREFIXES):
        return "'" + cleaned
    return cleaned


def apply_suppression(
    classified: ClassifiedRows,
    limits: ImportLimits,
    suppressions: SuppressionRepository,
) -> Result[ImportReport, ImportFailure]:
    suppressed = suppressions.filter_suppressed(
        [candidate.recipient.email for candidate in classified.candidates]
    )
    kept: list[NewRecipient] = []
    skipped = list(classified.skipped)
    for candidate in classified.candidates:
        if candidate.recipient.email in suppressed:
            skipped.append(
                SkippedRow(
                    candidate.row_number,
                    candidate.recipient.email.value,
                    SkipReason.SUPPRESSED,
                    candidate.recipient.email.value,
                )
            )
        else:
            kept.append(candidate.recipient)
    if len(kept) > limits.max_valid_rows:
        return Err(
            ImportFailure(
                ImportFileErrorKind.TOO_MANY_VALID_ROWS, valid_count=len(kept)
            )
        )
    skipped.sort(key=lambda skipped_row: skipped_row.row_number)
    return Ok(ImportReport(tuple(kept), tuple(skipped), classified.total_rows))
