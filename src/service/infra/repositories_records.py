import sqlite3
from datetime import datetime

from service.domain.records import (
    AccountId,
    AuditEvent,
    AuditRecord,
    LicenseRecord,
)
from service.infra.db import ServiceDatabase
from service.infra.repositories import parse_stamp, stamp


class SqliteAuditRepository:
    def __init__(self, database: ServiceDatabase) -> None:
        self.database = database

    def append(self, record: AuditRecord) -> None:
        account_id = record.account_id
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO audit_log(account_id, at, actor, action, detail) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    int(account_id) if account_id is not None else None,
                    stamp(record.at),
                    record.actor,
                    record.action,
                    record.detail,
                ),
            )

    def list_for_account(self, account_id: AccountId) -> tuple[AuditEvent, ...]:
        rows = self.database.connection.execute(
            "SELECT id, account_id, at, actor, action, detail FROM audit_log "
            "WHERE account_id = ? ORDER BY id",
            (int(account_id),),
        ).fetchall()
        return tuple(audit_from_row(row) for row in rows)

    def list_recent(self, limit: int) -> tuple[AuditEvent, ...]:
        rows = self.database.connection.execute(
            "SELECT id, account_id, at, actor, action, detail FROM audit_log "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return tuple(audit_from_row(row) for row in rows)


def audit_from_row(row: sqlite3.Row) -> AuditEvent:
    at = parse_stamp(str(row["at"]))
    if at is None:
        raise ValueError("audit event missing time")
    return AuditEvent(
        int(row["id"]),
        AccountId(int(row["account_id"])) if row["account_id"] is not None else None,
        at,
        str(row["actor"]),
        str(row["action"]),
        str(row["detail"]),
    )


class SqliteLicenseRepository:
    def __init__(self, database: ServiceDatabase) -> None:
        self.database = database

    def record_issued(
        self, token_id: str, account_id: AccountId, expires_at: datetime
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO licenses(token_id, account_id, expires_at, revoked_at) "
                "VALUES (?, ?, ?, NULL)",
                (token_id, int(account_id), stamp(expires_at)),
            )

    def revoke(self, token_id: str, at: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE licenses SET revoked_at = ? WHERE token_id = ?",
                (stamp(at), token_id),
            )

    def revoke_all_for_account(self, account_id: AccountId, at: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE licenses SET revoked_at = ? WHERE account_id = ? "
                "AND revoked_at IS NULL",
                (stamp(at), int(account_id)),
            )

    def is_revoked(self, token_id: str) -> bool:
        row = self.database.connection.execute(
            "SELECT revoked_at FROM licenses WHERE token_id = ?",
            (token_id,),
        ).fetchone()
        if row is None:
            return True
        return row["revoked_at"] is not None

    def latest_for_account(self, account_id: AccountId) -> LicenseRecord | None:
        row = self.database.connection.execute(
            "SELECT expires_at, revoked_at FROM licenses WHERE account_id = ? "
            "ORDER BY expires_at DESC LIMIT 1",
            (int(account_id),),
        ).fetchone()
        if row is None:
            return None
        expires = parse_stamp(str(row["expires_at"]))
        if expires is None:
            return None
        revoked = parse_stamp(str(row["revoked_at"])) if row["revoked_at"] else None
        return LicenseRecord(expires, revoked)
