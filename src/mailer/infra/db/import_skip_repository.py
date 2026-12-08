import sqlite3
from collections.abc import Sequence

from mailer.domain.import_types import SkippedRow, SkipReason
from mailer.domain.values import CampaignId
from mailer.infra.db.database import Database


class SqliteImportSkipRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def add_many(self, campaign_id: CampaignId, rows: Sequence[SkippedRow]) -> None:
        with self.database.transaction():
            self.database.connection.executemany(
                "INSERT INTO import_skips(campaign_id, row_number, email_text, "
                "reason, detail) VALUES (?, ?, ?, ?, ?)",
                tuple(
                    (
                        int(campaign_id),
                        row.row_number,
                        row.email_text,
                        row.reason.value,
                        row.detail,
                    )
                    for row in rows
                ),
            )

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[SkippedRow, ...]:
        rows = self.database.connection.execute(
            "SELECT row_number, email_text, reason, detail FROM import_skips "
            "WHERE campaign_id = ? ORDER BY row_number, id",
            (int(campaign_id),),
        ).fetchall()
        return tuple(skipped_row_from_row(row) for row in rows)


def skipped_row_from_row(row: sqlite3.Row) -> SkippedRow:
    return SkippedRow(
        int(row["row_number"]),
        str(row["email_text"]),
        SkipReason(str(row["reason"])),
        str(row["detail"]),
    )
