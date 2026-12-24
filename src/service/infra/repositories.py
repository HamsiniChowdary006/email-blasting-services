import sqlite3
from datetime import UTC, datetime

from service.domain.records import (
    Account,
    AccountId,
    AccountStatus,
    DocumentId,
    DocumentKind,
    DocumentMeta,
    NewAccount,
    OtpChallenge,
)
from service.infra.db import ServiceDatabase


def stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def parse_stamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)


def account_from_row(row: sqlite3.Row) -> Account:
    return Account(
        AccountId(int(row["id"])),
        str(row["name"]),
        str(row["business_name"]),
        str(row["business_email"]),
        str(row["sending_domain"]),
        str(row["intended_use"]),
        AccountStatus(str(row["status"])),
        bool(row["email_verified"]),
        bool(row["domain_verified"]),
        str(row["domain_proof_value"]),
        str(row["account_token_hash"]),
        int(row["risk_score"]) if row["risk_score"] is not None else None,
        str(row["decision_reason"]),
        parse_stamp(str(row["created_at"])),
        parse_stamp(str(row["updated_at"])),
        int(row["verification_attempts"]),
        str(row["identity_fingerprint"]) if row["identity_fingerprint"] else None,
        bool(row["duplicate_identity"]),
    )


class SqliteAccountRepository:
    def __init__(self, database: ServiceDatabase) -> None:
        self.database = database

    def create(self, account: NewAccount, now: datetime) -> AccountId:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO accounts(name, business_name, business_email, "
                "sending_domain, intended_use, status, domain_proof_value, "
                "account_token_hash, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    account.name,
                    account.business_name,
                    account.business_email,
                    account.sending_domain,
                    account.intended_use,
                    AccountStatus.PENDING_EMAIL.value,
                    account.domain_proof_value,
                    account.account_token_hash,
                    stamp(now),
                    stamp(now),
                ),
            )
        return AccountId(int(cursor.lastrowid or 0))

    def get(self, account_id: AccountId) -> Account | None:
        row = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts WHERE id = ?",
            (int(account_id),),
        ).fetchone()
        return account_from_row(row) if row is not None else None

    def get_by_email(self, email: str) -> Account | None:
        row = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts "
            "WHERE business_email = ?",
            (email,),
        ).fetchone()
        return account_from_row(row) if row is not None else None

    def verified_domain_owner(self, domain: str) -> Account | None:
        row = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts "
            "WHERE sending_domain = ? AND domain_verified = 1 ORDER BY id LIMIT 1",
            (domain,),
        ).fetchone()
        return account_from_row(row) if row is not None else None

    def set_status(
        self, account_id: AccountId, status: AccountStatus, reason: str, now: datetime
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET status = ?, decision_reason = ?, updated_at = ? "
                "WHERE id = ?",
                (status.value, reason, stamp(now), int(account_id)),
            )

    def set_email_verified(self, account_id: AccountId, now: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET email_verified = 1, updated_at = ? WHERE id = ?",
                (stamp(now), int(account_id)),
            )

    def set_domain_verified(self, account_id: AccountId, now: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET domain_verified = 1, updated_at = ? WHERE id = ?",
                (stamp(now), int(account_id)),
            )

    def set_risk(
        self, account_id: AccountId, score: int, reason: str, now: datetime
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET risk_score = ?, decision_reason = ?, "
                "updated_at = ? WHERE id = ?",
                (score, reason, stamp(now), int(account_id)),
            )

    def set_account_token_hash(
        self, account_id: AccountId, token_hash: str, now: datetime
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET account_token_hash = ?, "
                "updated_at = ? WHERE id = ?",
                (token_hash, stamp(now), int(account_id)),
            )

    def list_by_status(self, status: AccountStatus) -> tuple[Account, ...]:
        rows = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts "
            "WHERE status = ? ORDER BY id",
            (status.value,),
        ).fetchall()
        return tuple(account_from_row(row) for row in rows)

    def list_all(self) -> tuple[Account, ...]:
        rows = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts ORDER BY id"
        ).fetchall()
        return tuple(account_from_row(row) for row in rows)

    def increment_verification_attempts(
        self, account_id: AccountId, now: datetime
    ) -> int:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET verification_attempts = "
                "verification_attempts + 1, updated_at = ? WHERE id = ?",
                (stamp(now), int(account_id)),
            )
            row = self.database.connection.execute(
                "SELECT verification_attempts FROM accounts WHERE id = ?",
                (int(account_id),),
            ).fetchone()
        return int(row["verification_attempts"]) if row is not None else 0

    def set_identity_markers(
        self,
        account_id: AccountId,
        fingerprint: str | None,
        duplicate: bool,
        now: datetime,
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE accounts SET identity_fingerprint = ?, "
                "duplicate_identity = ?, "
                "updated_at = ? WHERE id = ?",
                (fingerprint, int(duplicate), stamp(now), int(account_id)),
            )

    def account_with_fingerprint(self, fingerprint: str) -> Account | None:
        row = self.database.connection.execute(
            "SELECT id, name, business_name, business_email, sending_domain, "
            "intended_use, status, email_verified, domain_verified, "
            "domain_proof_value, account_token_hash, risk_score, "
            "decision_reason, created_at, updated_at, verification_attempts, "
            "identity_fingerprint, duplicate_identity FROM accounts "
            "WHERE identity_fingerprint = ? ORDER BY id LIMIT 1",
            (fingerprint,),
        ).fetchone()
        return account_from_row(row) if row is not None else None


class SqliteOtpRepository:
    def __init__(self, database: ServiceDatabase) -> None:
        self.database = database

    def create(self, challenge: OtpChallenge) -> None:
        created = challenge.created_at
        expires = challenge.expires_at
        if created is None or expires is None:
            raise ValueError("otp challenge needs timestamps")
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO otp_challenges(account_id, code_hash, attempts, "
                "created_at, expires_at, consumed_at) VALUES (?, ?, ?, ?, ?, NULL) "
                "ON CONFLICT(account_id) DO UPDATE SET code_hash = excluded.code_hash, "
                "attempts = 0, created_at = excluded.created_at, "
                "expires_at = excluded.expires_at, consumed_at = NULL",
                (
                    int(challenge.account_id),
                    challenge.code_hash,
                    challenge.attempts,
                    stamp(created),
                    stamp(expires),
                ),
            )

    def latest(self, account_id: AccountId) -> OtpChallenge | None:
        row = self.database.connection.execute(
            "SELECT account_id, code_hash, attempts, created_at, expires_at, "
            "consumed_at FROM otp_challenges WHERE account_id = ?",
            (int(account_id),),
        ).fetchone()
        if row is None:
            return None
        return OtpChallenge(
            AccountId(int(row["account_id"])),
            str(row["code_hash"]),
            int(row["attempts"]),
            parse_stamp(str(row["created_at"])),
            parse_stamp(str(row["expires_at"])),
            parse_stamp(str(row["consumed_at"])) if row["consumed_at"] else None,
        )

    def record_attempt(self, account_id: AccountId, attempts: int) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE otp_challenges SET attempts = ? WHERE account_id = ?",
                (attempts, int(account_id)),
            )

    def consume(self, account_id: AccountId, at: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE otp_challenges SET consumed_at = ? WHERE account_id = ?",
                (stamp(at), int(account_id)),
            )


class SqliteDocumentRepository:
    def __init__(self, database: ServiceDatabase) -> None:
        self.database = database
        self._pending: dict[str, bytes] = {}

    def stage(self, storage_key: str, content: bytes) -> None:
        self._pending[storage_key] = content

    def add(self, meta: DocumentMeta, storage_key: str) -> DocumentId:
        content = self._pending.pop(storage_key, b"")
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO documents(account_id, kind, filename, content_type, "
                "size_bytes, sha256, storage_key, content, uploaded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(meta.account_id),
                    meta.kind.value,
                    meta.filename,
                    meta.content_type,
                    meta.size_bytes,
                    meta.sha256,
                    storage_key,
                    content,
                    stamp(meta.uploaded_at),
                ),
            )
        return DocumentId(int(cursor.lastrowid or 0))

    def list_for_account(self, account_id: AccountId) -> tuple[DocumentMeta, ...]:
        rows = self.database.connection.execute(
            "SELECT id, account_id, kind, filename, content_type, size_bytes, "
            "sha256, uploaded_at FROM documents WHERE account_id = ? ORDER BY id",
            (int(account_id),),
        ).fetchall()
        return tuple(document_from_row(row) for row in rows)

    def delete_for_account(self, account_id: AccountId) -> int:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "DELETE FROM documents WHERE account_id = ?",
                (int(account_id),),
            )
        return int(cursor.rowcount)

    def storage_key(self, document_id: DocumentId) -> str | None:
        row = self.database.connection.execute(
            "SELECT storage_key FROM documents WHERE id = ?",
            (int(document_id),),
        ).fetchone()
        return str(row["storage_key"]) if row is not None else None

    def content_for_key(self, storage_key: str) -> bytes | None:
        row = self.database.connection.execute(
            "SELECT content FROM documents WHERE storage_key = ?",
            (storage_key,),
        ).fetchone()
        return bytes(row["content"]) if row is not None else None


def document_from_row(row: sqlite3.Row) -> DocumentMeta:
    uploaded = parse_stamp(str(row["uploaded_at"]))
    if uploaded is None:
        raise ValueError("document missing upload time")
    return DocumentMeta(
        DocumentId(int(row["id"])),
        AccountId(int(row["account_id"])),
        DocumentKind(str(row["kind"])),
        str(row["filename"]),
        str(row["content_type"]),
        int(row["size_bytes"]),
        str(row["sha256"]),
        uploaded,
    )


class SqliteDocumentStore:
    def __init__(self, documents: SqliteDocumentRepository) -> None:
        self.documents = documents
        self.counter = 0

    def put(self, account_id: AccountId, kind: DocumentKind, content: bytes) -> str:
        self.counter += 1
        key = f"{int(account_id)}/{kind.value}/{self.counter}"
        self.documents.stage(key, content)
        return key

    def get(self, storage_key: str) -> bytes | None:
        return self.documents.content_for_key(storage_key)
