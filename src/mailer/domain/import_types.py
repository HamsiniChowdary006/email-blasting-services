from dataclasses import dataclass
from enum import Enum

from mailer.domain.records import ListType, NewRecipient


class SkipReason(str, Enum):
    INVALID_EMAIL = "invalid_email"
    DUPLICATE = "duplicate"
    SUPPRESSED = "suppressed"
    INVALID_LIST_TYPE = "invalid_list_type"
    FIELD_TOO_LONG = "field_too_long"
    MALFORMED_ROW = "malformed_row"


class ImportFileErrorKind(str, Enum):
    EMPTY_FILE = "empty_file"
    UNSUPPORTED_FORMAT = "unsupported_format"
    FILE_TOO_LARGE = "file_too_large"
    TOO_MANY_ROWS = "too_many_rows"
    UNREADABLE = "unreadable"
    MISSING_EMAIL_COLUMN = "missing_email_column"
    DUPLICATE_HEADER = "duplicate_header"
    TOO_MANY_VALID_ROWS = "too_many_valid_rows"


@dataclass(frozen=True)
class ImportFailure:
    kind: ImportFileErrorKind
    valid_count: int = 0
    found_headers: tuple[str, ...] = ()

    @staticmethod
    def empty_file() -> "ImportFailure":
        return ImportFailure(ImportFileErrorKind.EMPTY_FILE)

    @staticmethod
    def unreadable() -> "ImportFailure":
        return ImportFailure(ImportFileErrorKind.UNREADABLE)

    @staticmethod
    def too_many_rows() -> "ImportFailure":
        return ImportFailure(ImportFileErrorKind.TOO_MANY_ROWS)


@dataclass(frozen=True)
class ImportLimits:
    max_file_bytes: int = 5_000_000
    max_rows: int = 5_000
    max_valid_rows: int = 500
    max_field_length: int = 200


@dataclass(frozen=True)
class ImportRequest:
    filename: str
    data: bytes
    limits: ImportLimits = ImportLimits()


@dataclass(frozen=True)
class RawRow:
    number: int
    cells: tuple[str, ...]


@dataclass(frozen=True)
class RawTable:
    headers: tuple[str, ...]
    rows: tuple[RawRow, ...]


@dataclass(frozen=True)
class SkippedRow:
    row_number: int
    email_text: str
    reason: SkipReason
    detail: str


@dataclass(frozen=True)
class ImportReport:
    kept: tuple[NewRecipient, ...]
    skipped: tuple[SkippedRow, ...]
    total_rows: int

    def count_kept(self, list_type: ListType) -> int:
        return sum(1 for row in self.kept if row.list_type is list_type)

    def count_skipped(self, reason: SkipReason) -> int:
        return sum(1 for row in self.skipped if row.reason is reason)
