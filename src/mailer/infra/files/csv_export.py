import csv
from io import StringIO
from typing import Sequence

from mailer.domain.import_types import SkippedRow
from mailer.domain.records import (
    CampaignExportRow,
    NewRecipient,
    Suppression,
)
from mailer.domain.states import RecipientStatus

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


CAMPAIGN_EXPORT_STATUSES = (
    RecipientStatus.PENDING,
    RecipientStatus.SCHEDULED,
    RecipientStatus.SENDING,
    RecipientStatus.SENT,
    RecipientStatus.SUPPRESSED,
    RecipientStatus.CANCELLED,
    RecipientStatus.FAILED,
    RecipientStatus.NEEDS_REVIEW,
    RecipientStatus.BOUNCED,
    RecipientStatus.COMPLAINED,
)


class CsvExporter:
    def contacts_csv(self, rows: Sequence[NewRecipient]) -> str:
        lines = [("email", "first_name", "last_name", "company", "list_type")]
        lines.extend(
            (
                row.email.value,
                row.first_name,
                row.last_name,
                row.company,
                row.list_type.value,
            )
            for row in rows
        )
        return write_csv(lines)

    def campaigns_csv(self, rows: Sequence[CampaignExportRow]) -> str:
        header = (
            "campaign_id",
            "name",
            "created_at",
            "status",
            "source_filename",
            "subject",
            "total",
        ) + tuple(status.value for status in CAMPAIGN_EXPORT_STATUSES)
        lines = [header]
        lines.extend(campaign_export_line(row) for row in rows)
        return write_csv(lines)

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


def campaign_export_line(row: CampaignExportRow) -> tuple[str, ...]:
    campaign = row.campaign
    return (
        str(int(campaign.id)),
        campaign.name,
        campaign.created_at.isoformat(),
        campaign.status.value,
        campaign.source_filename,
        campaign.subject_snapshot,
        str(campaign.total),
    ) + tuple(str(row.counts.get(status, 0)) for status in CAMPAIGN_EXPORT_STATUSES)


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
