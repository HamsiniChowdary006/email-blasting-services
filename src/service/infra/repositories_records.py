from datetime import datetime  # noqa: I001

from mailer.domain.retention import audit_log_cutoff
from service.domain.identity import (
    IdentityAttempt,
    IdentityDocumentType,
    IdentityNameMatch,
    IdentitySession,
    IdentitySessionState,
)
from service.domain.records import (
    AccountId,
    AuditEvent,
    AuditRecord,
    LicenseRecord,
)
from service.infra.db import AccountDatabase, DatabaseRow
from service.infra.repositories import parse_stamp, stamp
from service.infra.row_values import (
    row_flag,
    row_int,
    row_optional_int,
    row_optional_text,
    row_text,
)

from service.domain.activation import (
    ActivationNotice,
    ChecklistEntry,
    ChecklistItem,
)


class AuditRepository:
    def __init__(self, database: AccountDatabase) -> None:
        self.database = database

    def append(self, record: AuditRecord) -> None:
        account_id = record.account_id
        with self.database.transaction():
            self.database.connection.execute(
                "DELETE FROM audit_log WHERE at < ?",
                (stamp(audit_log_cutoff(record.at)),),
            )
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


def audit_from_row(row: DatabaseRow) -> AuditEvent:
    at = parse_stamp(row_text(row, "at"))
    if at is None:
        raise ValueError("audit event missing time")
    account_id = row_optional_int(row, "account_id")
    return AuditEvent(
        row_int(row, "id"),
        AccountId(account_id) if account_id is not None else None,
        at,
        row_text(row, "actor"),
        row_text(row, "action"),
        row_text(row, "detail"),
    )


class LicenseRepository:
    def __init__(self, database: AccountDatabase) -> None:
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
        expires = parse_stamp(row_text(row, "expires_at"))
        if expires is None:
            return None
        revoked = parse_stamp(row_optional_text(row, "revoked_at"))
        return LicenseRecord(expires, revoked)


class IdentitySessionRepository:
    def __init__(self, database: AccountDatabase) -> None:
        self.database = database

    def get_for_account(self, account_id: AccountId) -> IdentitySession | None:
        row = self.database.connection.execute(
            "SELECT account_id, provider_session_id, state, document_type, "
            "name_match, created_at, expires_at, decided_at, attempt_number, "
            "failure_reasons, duplicate_identity, identity_fingerprint "
            "FROM identity_sessions WHERE account_id = ?",
            (int(account_id),),
        ).fetchone()
        return identity_from_row(row) if row is not None else None

    def get_by_provider_session_id(
        self, provider_session_id: str
    ) -> IdentitySession | None:
        row = self.database.connection.execute(
            "SELECT account_id, provider_session_id, state, document_type, "
            "name_match, created_at, expires_at, decided_at, attempt_number, "
            "failure_reasons, duplicate_identity, identity_fingerprint "
            "FROM identity_sessions WHERE provider_session_id = ?",
            (provider_session_id,),
        ).fetchone()
        return identity_from_row(row) if row is not None else None

    def save(self, session: IdentitySession) -> None:
        if (
            session.provider_session_id is None
            or session.created_at is None
            or session.expires_at is None
        ):
            raise ValueError("only started identity sessions are stored")
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO identity_sessions(account_id, provider_session_id, "
                "state, document_type, name_match, created_at, expires_at, "
                "decided_at, attempt_number, failure_reasons, "
                "duplicate_identity, identity_fingerprint) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(account_id) DO UPDATE SET "
                "provider_session_id = excluded.provider_session_id, "
                "state = excluded.state, "
                "document_type = excluded.document_type, "
                "name_match = excluded.name_match, "
                "created_at = excluded.created_at, "
                "expires_at = excluded.expires_at, "
                "decided_at = excluded.decided_at, "
                "attempt_number = excluded.attempt_number, "
                "failure_reasons = excluded.failure_reasons, "
                "duplicate_identity = excluded.duplicate_identity, "
                "identity_fingerprint = excluded.identity_fingerprint",
                (
                    int(session.account_id),
                    session.provider_session_id,
                    session.state.value,
                    session.document_type.value if session.document_type else None,
                    session.name_match.value if session.name_match else None,
                    stamp(session.created_at),
                    stamp(session.expires_at),
                    stamp(session.decided_at) if session.decided_at else None,
                    session.attempt_number,
                    ",".join(session.failure_reasons),
                    int(session.duplicate_identity),
                    session.identity_fingerprint,
                ),
            )

    def record_attempt(self, session: IdentitySession) -> None:
        if session.provider_session_id is None or session.created_at is None:
            raise ValueError("only started identity sessions are recorded")
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO identity_attempts(account_id, attempt_number, "
                "provider_session_id, state, failure_reasons, "
                "duplicate_identity, created_at, decided_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(provider_session_id) DO UPDATE SET "
                "state = excluded.state, "
                "failure_reasons = excluded.failure_reasons, "
                "duplicate_identity = excluded.duplicate_identity, "
                "decided_at = excluded.decided_at",
                (
                    int(session.account_id),
                    session.attempt_number,
                    session.provider_session_id,
                    session.state.value,
                    ",".join(session.failure_reasons),
                    int(session.duplicate_identity),
                    stamp(session.created_at),
                    stamp(session.decided_at) if session.decided_at else None,
                ),
            )

    def list_attempts(self, account_id: AccountId) -> tuple[IdentityAttempt, ...]:
        rows = self.database.connection.execute(
            "SELECT account_id, attempt_number, provider_session_id, state, "
            "failure_reasons, duplicate_identity, created_at, decided_at "
            "FROM identity_attempts WHERE account_id = ? ORDER BY attempt_number",
            (int(account_id),),
        ).fetchall()
        return tuple(attempt_from_row(row) for row in rows)

    def claim_webhook_event(self, event_id: str, at: datetime) -> bool:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT OR IGNORE INTO webhook_events(event_id, processed_at) "
                "VALUES (?, ?)",
                (event_id, stamp(at)),
            )
        return int(cursor.rowcount) == 1


def split_reasons(value: object) -> tuple[str, ...]:
    text = str(value or "")
    return tuple(part for part in text.split(",") if part)


def identity_from_row(row: DatabaseRow) -> IdentitySession:
    document_type = row_optional_text(row, "document_type")
    name_match = row_optional_text(row, "name_match")
    return IdentitySession(
        AccountId(row_int(row, "account_id")),
        row_text(row, "provider_session_id"),
        IdentitySessionState(row_text(row, "state")),
        IdentityDocumentType(document_type) if document_type else None,
        IdentityNameMatch(name_match) if name_match else None,
        parse_stamp(row_text(row, "created_at")),
        parse_stamp(row_text(row, "expires_at")),
        parse_stamp(row_optional_text(row, "decided_at")),
        row_int(row, "attempt_number"),
        split_reasons(row["failure_reasons"]),
        row_flag(row, "duplicate_identity"),
        row_optional_text(row, "identity_fingerprint"),
    )


def attempt_from_row(row: DatabaseRow) -> IdentityAttempt:
    created = parse_stamp(row_text(row, "created_at"))
    if created is None:
        raise ValueError("identity attempt missing creation time")
    return IdentityAttempt(
        AccountId(row_int(row, "account_id")),
        row_int(row, "attempt_number"),
        row_text(row, "provider_session_id"),
        IdentitySessionState(row_text(row, "state")),
        split_reasons(row["failure_reasons"]),
        row_flag(row, "duplicate_identity"),
        created,
        parse_stamp(row_optional_text(row, "decided_at")),
    )


class ActivationRepository:
    def __init__(self, database: AccountDatabase) -> None:
        self.database = database

    def checklist_entries(self, account_id: AccountId) -> tuple[ChecklistEntry, ...]:
        rows = self.database.connection.execute(
            "SELECT account_id, item, evidence, signed_by, signed_at "
            "FROM verification_checklist WHERE account_id = ? ORDER BY item",
            (int(account_id),),
        ).fetchall()
        return tuple(checklist_entry_from_row(row) for row in rows)

    def save_checklist_entry(self, entry: ChecklistEntry) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO verification_checklist(account_id, item, evidence, "
                "signed_by, signed_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(account_id, item) DO UPDATE SET "
                "evidence = excluded.evidence, signed_by = excluded.signed_by, "
                "signed_at = excluded.signed_at",
                (
                    int(entry.account_id),
                    entry.item.value,
                    entry.evidence,
                    entry.signed_by,
                    stamp(entry.signed_at),
                ),
            )

    def notice_for(self, account_id: AccountId) -> ActivationNotice | None:
        row = self.database.connection.execute(
            "SELECT account_id, reference, issued_by, issued_at "
            "FROM activation_notices WHERE account_id = ?",
            (int(account_id),),
        ).fetchone()
        return notice_from_row(row) if row is not None else None

    def save_notice(self, notice: ActivationNotice) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO activation_notices(account_id, reference, "
                "issued_by, issued_at) VALUES (?, ?, ?, ?)",
                (
                    int(notice.account_id),
                    notice.reference,
                    notice.issued_by,
                    stamp(notice.issued_at),
                ),
            )


def checklist_entry_from_row(row: DatabaseRow) -> ChecklistEntry:
    signed_at = parse_stamp(row_text(row, "signed_at"))
    if signed_at is None:
        raise ValueError("checklist entry missing sign-off time")
    return ChecklistEntry(
        AccountId(row_int(row, "account_id")),
        ChecklistItem(row_text(row, "item")),
        row_text(row, "evidence"),
        row_text(row, "signed_by"),
        signed_at,
    )


def notice_from_row(row: DatabaseRow) -> ActivationNotice:
    issued_at = parse_stamp(row_text(row, "issued_at"))
    if issued_at is None:
        raise ValueError("activation notice missing issue time")
    return ActivationNotice(
        AccountId(row_int(row, "account_id")),
        row_text(row, "reference"),
        row_text(row, "issued_by"),
        issued_at,
    )
