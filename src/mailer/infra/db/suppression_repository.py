import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime

from mailer.domain.records import Suppression, SuppressionReason
from mailer.domain.values import CampaignId, EmailAddress
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import required_timestamp, utc_timestamp

FILTER_CHUNK_SIZE = 500


class SqliteSuppressionRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def add(
        self,
        email: EmailAddress,
        reason: SuppressionReason,
        created_at: datetime,
        source_campaign_id: CampaignId | None,
    ) -> bool:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO suppressions(email, reason, created_at, "
                "source_campaign_id) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(email) DO NOTHING",
                (
                    email.value,
                    reason.value,
                    utc_timestamp(created_at),
                    source_campaign_id,
                ),
            )
        return cursor.rowcount == 1

    def contains(self, email: EmailAddress) -> bool:
        row = self.database.connection.execute(
            "SELECT 1 FROM suppressions WHERE email = ?", (email.value,)
        ).fetchone()
        return row is not None

    def filter_suppressed(
        self, emails: Sequence[EmailAddress]
    ) -> frozenset[EmailAddress]:
        suppressed: set[EmailAddress] = set()
        for start in range(0, len(emails), FILTER_CHUNK_SIZE):
            chunk = emails[start : start + FILTER_CHUNK_SIZE]
            rows = self.database.connection.execute(
                "SELECT email FROM suppressions WHERE email IN "
                "(SELECT value FROM json_each(?))",
                (json.dumps([email.value for email in chunk]),),
            ).fetchall()
            suppressed.update(EmailAddress(str(row["email"])) for row in rows)
        return frozenset(suppressed)

    def search(self, query: str, limit: int, offset: int) -> tuple[Suppression, ...]:
        rows = self.database.connection.execute(
            "SELECT email, reason, created_at, source_campaign_id "
            "FROM suppressions WHERE instr(email, ?) > 0 "
            "ORDER BY email ASC LIMIT ? OFFSET ?",
            (query, limit, offset),
        ).fetchall()
        return tuple(suppression_from_row(row) for row in rows)

    def count(self) -> int:
        row = self.database.connection.execute(
            "SELECT COUNT(*) AS count FROM suppressions"
        ).fetchone()
        return int(row["count"])


def suppression_from_row(row: sqlite3.Row) -> Suppression:
    return Suppression(
        EmailAddress(str(row["email"])),
        SuppressionReason(str(row["reason"])),
        required_timestamp(str(row["created_at"])),
        campaign_id_or_none(row["source_campaign_id"]),
    )


def campaign_id_or_none(value: object) -> CampaignId | None:
    return CampaignId(int(str(value))) if value is not None else None
