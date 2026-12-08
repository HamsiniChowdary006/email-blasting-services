import sqlite3
from datetime import datetime

from mailer.domain.records import TemplateRecord
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import required_timestamp, utc_timestamp


class SqliteTemplateRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self) -> TemplateRecord | None:
        row = self.database.connection.execute(
            "SELECT subject, body_text, updated_at FROM template WHERE id = 1"
        ).fetchone()
        return template_from_row(row) if row is not None else None

    def save(self, subject: str, body_text: str, now: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO template(id, subject, body_text, updated_at) "
                "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "subject = excluded.subject, body_text = excluded.body_text, "
                "updated_at = excluded.updated_at",
                (subject, body_text, utc_timestamp(now)),
            )


def template_from_row(row: sqlite3.Row) -> TemplateRecord:
    return TemplateRecord(
        str(row["subject"]),
        str(row["body_text"]),
        required_timestamp(str(row["updated_at"])),
    )
