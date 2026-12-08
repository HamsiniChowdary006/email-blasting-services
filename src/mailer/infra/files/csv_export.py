import csv
from io import StringIO
from typing import Sequence

from mailer.domain.import_types import SkippedRow
from mailer.domain.records import Suppression

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class CsvExporter:
    def suppression_csv(self, rows: Sequence[Suppression]) -> str:
        lines = [("email", "reason", "date")]
        lines.extend(
            (row.email.value, row.reason.value, row.created_at.date().isoformat())
            for row in rows
        )
        return write_csv(lines)

    def skipped_csv(self, rows: Sequence[SkippedRow]) -> str:
        lines = [("row", "email", "reason", "detail")]
        lines.extend(
            (str(row.row_number), row.email_text, row.reason.value, row.detail)
            for row in rows
        )
        return write_csv(lines)

    def example_csv(self) -> str:
        return write_csv(
            [
                ("email", "first_name", "last_name", "company", "list_type"),
                ("jane@example.com", "Jane", "Doe", "Acme", "cold"),
                ("bob@example.com", "Bob", "Smith", "Globex", "opt_in"),
            ]
        )


def write_csv(lines: Sequence[Sequence[str]]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    for line in lines:
        writer.writerow([neutralize(cell) for cell in line])
    return output.getvalue()


def neutralize(cell: str) -> str:
    stripped = cell.lstrip(" \t")
    if stripped.startswith(FORMULA_PREFIXES) and not cell.startswith("'"):
        return "'" + cell
    return cell
