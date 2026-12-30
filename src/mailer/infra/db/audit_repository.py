import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.records import AuditEntry
from mailer.domain.retention import audit_log_cutoff
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import required_timestamp, utc_timestamp


class SqliteAuditRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def append(
        self, at: datetime, actor: str, action: str, detail: Mapping[str, str]
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "DELETE FROM audit_log WHERE at < ?",
                (utc_timestamp(audit_log_cutoff(at)),),
            )
            self.database.connection.execute(
                "INSERT INTO audit_log(at, actor, action, detail_json) "
                "VALUES (?, ?, ?, ?)",
                (
                    utc_timestamp(at),
                    actor,
                    action,
                    json.dumps(dict(detail), sort_keys=True),
                ),
            )

    def recent(self, limit: int) -> tuple[AuditEntry, ...]:
        rows = self.database.connection.execute(
            "SELECT id, at, actor, action, detail_json FROM audit_log "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return tuple(audit_entry_from_row(row) for row in rows)


def audit_entry_from_row(row: sqlite3.Row) -> AuditEntry:
    return AuditEntry(
        int(row["id"]),
        required_timestamp(str(row["at"])),
        str(row["actor"]),
        str(row["action"]),
        detail_from_json(str(row["detail_json"])),
    )


def detail_from_json(value: str) -> dict[str, str]:
    parsed: object = json.loads(value)
    if not isinstance(parsed, dict):
        raise ProgrammerError("Stored audit detail is not a JSON object.")
    detail: dict[str, str] = {}
    for key, item in parsed.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise ProgrammerError("Stored audit detail values must be strings.")
        detail[key] = item
    return detail
