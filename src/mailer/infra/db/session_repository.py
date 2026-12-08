import sqlite3
from datetime import datetime

from mailer.domain.records import SessionRecord
from mailer.domain.values import SessionIdHash, UserId
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import required_timestamp, utc_timestamp


class SqliteSessionRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create(self, record: SessionRecord) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO sessions(id_hash, user_id, created_at, "
                "last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                (
                    str(record.id_hash),
                    int(record.user_id),
                    utc_timestamp(record.created_at),
                    utc_timestamp(record.last_seen_at),
                    utc_timestamp(record.expires_at),
                ),
            )

    def get(self, id_hash: SessionIdHash) -> SessionRecord | None:
        row = self.database.connection.execute(
            "SELECT id_hash, user_id, created_at, last_seen_at, expires_at "
            "FROM sessions WHERE id_hash = ?",
            (str(id_hash),),
        ).fetchone()
        return session_from_row(row) if row is not None else None

    def touch(self, id_hash: SessionIdHash, last_seen_at: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE sessions SET last_seen_at = ? WHERE id_hash = ?",
                (utc_timestamp(last_seen_at), str(id_hash)),
            )

    def delete(self, id_hash: SessionIdHash) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "DELETE FROM sessions WHERE id_hash = ?",
                (str(id_hash),),
            )

    def delete_for_user(self, user_id: UserId) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "DELETE FROM sessions WHERE user_id = ?",
                (int(user_id),),
            )


def session_from_row(row: sqlite3.Row) -> SessionRecord:
    return SessionRecord(
        SessionIdHash(str(row["id_hash"])),
        UserId(int(row["user_id"])),
        required_timestamp(str(row["created_at"])),
        required_timestamp(str(row["last_seen_at"])),
        required_timestamp(str(row["expires_at"])),
    )
