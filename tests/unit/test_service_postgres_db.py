import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from service import bootstrap
from service.config import settings_from_mapping
from service.domain.identity import IdentitySession, IdentitySessionState
from service.domain.records import (
    AccountStatus,
    AuditRecord,
    DocumentId,
    DocumentKind,
    DocumentMeta,
    NewAccount,
    OtpChallenge,
)
from service.infra import postgres_db
from service.infra.db import SCHEMA, AccountDatabase, ServiceDatabase
from service.infra.postgres_db import PostgresServiceDatabase, postgres_sql
from service.infra.repositories import (
    AccountRepository,
    DocumentRepository,
    DocumentStore,
    OtpRepository,
)
from service.infra.repositories_records import (
    AuditRepository,
    IdentitySessionRepository,
    LicenseRepository,
)
from service.seed_demo import DemoSeedRefused, guard_issues, seed_demo_account

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
REMOTE_URL = (
    "postgresql://svc-user.test-ref:test-password"
    "@pooler.example.invalid:5432/postgres?sslmode=require"
)


class FakePostgresCursor:
    def __init__(self, connection: "FakePostgresConnection") -> None:
        self.connection = connection
        self.inner = connection.sqlite.cursor()
        self.rowcount = -1

    @property
    def description(self) -> Sequence[Sequence[object]] | None:
        return self.inner.description

    def execute(
        self, sql: str, parameters: Sequence[object] = ()
    ) -> "FakePostgresCursor":
        self.connection.statements.append(sql)
        returning = sql.endswith(" RETURNING id")
        translated = sql.removesuffix(" RETURNING id").replace("%s", "?")
        if translated.startswith("INSERT INTO webhook_events"):
            translated = translated.replace(
                "INSERT INTO", "INSERT OR IGNORE INTO", 1
            ).removesuffix(" ON CONFLICT (event_id) DO NOTHING")
        if translated.startswith(("CREATE TABLE", "ALTER TABLE")):
            self.rowcount = -1
            return self
        self.inner.execute(translated, tuple(parameters))
        self.rowcount = self.inner.rowcount
        if returning:
            self.connection.returning_id = int(self.inner.lastrowid or 0)
        return self

    def fetchone(self) -> tuple[object, ...] | None:
        if self.connection.returning_id is not None:
            value = self.connection.returning_id
            self.connection.returning_id = None
            return (value,)
        row = self.inner.fetchone()
        return tuple(row) if row is not None else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return [tuple(row) for row in self.inner.fetchall()]

    def close(self) -> None:
        self.inner.close()


class FakePostgresConnection:
    def __init__(self) -> None:
        self.sqlite = sqlite3.connect(":memory:", isolation_level=None)
        self.sqlite.executescript(SCHEMA)
        self.statements: list[str] = []
        self.returning_id: int | None = None
        self.closed = False

    def cursor(self) -> FakePostgresCursor:
        return FakePostgresCursor(self)

    def close(self) -> None:
        self.closed = True
        self.sqlite.close()


def postgres_database() -> tuple[PostgresServiceDatabase, FakePostgresConnection]:
    fake = FakePostgresConnection()
    database = PostgresServiceDatabase(REMOTE_URL, connect=lambda _url: fake)
    return database, fake


def test_placeholders_become_psycopg_parameters() -> None:
    sql = postgres_sql("SELECT id FROM accounts WHERE id = ? AND status = ?")
    assert sql == "SELECT id FROM accounts WHERE id = %s AND status = %s"


def test_literal_percent_is_escaped_for_psycopg() -> None:
    sql = postgres_sql("SELECT id FROM accounts WHERE name LIKE 'a%' AND id = ?")
    assert sql == "SELECT id FROM accounts WHERE name LIKE 'a%%' AND id = %s"


def test_account_and_document_inserts_return_the_new_id() -> None:
    account = postgres_sql("INSERT INTO accounts(name) VALUES (?)")
    document = postgres_sql("INSERT INTO documents(kind) VALUES (?)")
    audit = postgres_sql("INSERT INTO audit_log(action) VALUES (?)")
    assert account.endswith("RETURNING id")
    assert document.endswith("RETURNING id")
    assert not audit.endswith("RETURNING id")


def test_webhook_insert_or_ignore_becomes_on_conflict_do_nothing() -> None:
    sql = postgres_sql(
        "INSERT OR IGNORE INTO webhook_events(event_id, processed_at) VALUES (?, ?)"
    )
    assert sql == (
        "INSERT INTO webhook_events(event_id, processed_at) VALUES (%s, %s) "
        "ON CONFLICT (event_id) DO NOTHING"
    )


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA journal_mode=WAL",
        "INSERT OR REPLACE INTO accounts(name) VALUES (?)",
        "SELECT name FROM pragma_table_info(?)",
    ],
)
def test_sqlite_only_sql_is_refused_instead_of_sent(sql: str) -> None:
    with pytest.raises(ValueError, match="Postgres"):
        postgres_sql(sql)


def test_connect_disables_prepared_statements_for_the_pooler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakePostgresConnection()
    calls: list[tuple[str, dict[str, object]]] = []

    def connect(url: str, **kwargs: object) -> FakePostgresConnection:
        calls.append((url, kwargs))
        return fake

    monkeypatch.setattr(postgres_db, "psycopg", SimpleNamespace(connect=connect))
    database = PostgresServiceDatabase(REMOTE_URL)
    database.close()
    assert calls[0][0] == REMOTE_URL
    assert calls[0][1]["prepare_threshold"] is None
    assert calls[0][1]["autocommit"] is True
    assert calls[0][1]["keepalives"] == 1
    assert fake.closed


def test_schema_creation_covers_every_table_and_migration_column() -> None:
    database, fake = postgres_database()
    joined = "\n".join(fake.statements)
    for table in (
        "accounts",
        "otp_challenges",
        "documents",
        "audit_log",
        "identity_sessions",
        "identity_attempts",
        "webhook_events",
        "licenses",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in joined
    assert "GENERATED BY DEFAULT AS IDENTITY" in joined
    assert "content BYTEA NOT NULL" in joined
    assert "ADD COLUMN IF NOT EXISTS verification_attempts" in joined
    assert "ADD COLUMN IF NOT EXISTS identity_fingerprint" in joined
    assert fake.statements[0] == "BEGIN"
    assert fake.statements[-1] == "COMMIT"
    database.close()


def test_transaction_rolls_back_on_error_and_nests_as_one() -> None:
    database, fake = postgres_database()
    fake.statements.clear()
    with pytest.raises(RuntimeError, match="boom"):
        with database.transaction():
            with database.transaction():
                raise RuntimeError("boom")
    assert fake.statements == ["BEGIN", "ROLLBACK"]
    database.close()


def repository_scenario(database: AccountDatabase) -> dict[str, object]:
    accounts = AccountRepository(database)
    otps = OtpRepository(database)
    documents = DocumentRepository(database)
    store = DocumentStore(documents)
    audit = AuditRepository(database)
    licenses = LicenseRepository(database)
    identity = IdentitySessionRepository(database)
    account_id = accounts.create(
        NewAccount(
            "Asha Rao",
            "Asha Traders",
            "asha@asha.example",
            "asha.example",
            "Invoices",
            "proof-value",
            "token-hash-value",
        ),
        NOW,
    )
    accounts.set_email_verified(account_id, NOW)
    accounts.set_status(account_id, AccountStatus.APPROVED, "ok", NOW)
    attempts = accounts.increment_verification_attempts(account_id, NOW)
    otps.create(OtpChallenge(account_id, "code-hash", 0, NOW, NOW, None))
    otps.record_attempt(account_id, 2)
    otps.consume(account_id, NOW)
    key = store.put(account_id, DocumentKind.BUSINESS_REGISTRATION, b"pdf-bytes")
    document_id = documents.add(
        DocumentMeta(
            DocumentId(0),
            account_id,
            DocumentKind.BUSINESS_REGISTRATION,
            "gst.pdf",
            "application/pdf",
            9,
            "abc123",
            NOW,
        ),
        key,
    )
    audit.append(AuditRecord(account_id, NOW, "admin", "approved", "ok"))
    licenses.record_issued("token-1", account_id, NOW)
    identity.save(
        IdentitySession(
            account_id,
            "session-1",
            IdentitySessionState.PASSED,
            None,
            None,
            NOW,
            NOW,
            NOW,
            1,
            (),
            False,
            "fingerprint-1",
        )
    )
    account = accounts.get_by_email("asha@asha.example")
    challenge = otps.latest(account_id)
    session = identity.get_for_account(account_id)
    return {
        "account_id": int(account_id),
        "status": account.status.value if account else None,
        "email_verified": account.email_verified if account else None,
        "attempts": attempts,
        "otp_attempts": challenge.attempts if challenge else None,
        "otp_consumed": bool(challenge and challenge.consumed_at),
        "document_id": int(document_id),
        "document_content": store.get(key),
        "documents": len(documents.list_for_account(account_id)),
        "audit": [event.action for event in audit.list_for_account(account_id)],
        "license_revoked": licenses.is_revoked("token-1"),
        "identity_state": session.state.value if session else None,
        "webhook_first": identity.claim_webhook_event("event-1", NOW),
        "webhook_replay": identity.claim_webhook_event("event-1", NOW),
    }


def test_repository_layer_behaves_the_same_on_sqlite_and_postgres(
    tmp_path: Path,
) -> None:
    sqlite = ServiceDatabase(tmp_path / "service.db")
    postgres, _fake = postgres_database()
    try:
        assert repository_scenario(postgres) == repository_scenario(sqlite)
    finally:
        sqlite.close()
        postgres.close()


def test_bootstrap_uses_postgres_only_when_a_database_url_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []

    class RecordingDatabase:
        def __init__(self, database_url: str) -> None:
            opened.append(database_url)
            self.inner, _fake = postgres_database()
            self.connection = self.inner.connection

        def transaction(self) -> object:
            return self.inner.transaction()

        def close(self) -> None:
            self.inner.close()

    monkeypatch.setattr(bootstrap, "PostgresServiceDatabase", RecordingDatabase)
    values = {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_DATABASE_URL": REMOTE_URL,
    }
    built = bootstrap.build_from_settings(settings_from_mapping(values))
    built.database.close()
    assert opened == [REMOTE_URL]
    assert not (tmp_path / "service.db").exists()


def test_demo_seed_refuses_to_write_to_postgres() -> None:
    values = {
        "SERVICE_APP_SECRET": "unit-test-app-value-0123456789-abcd",
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_DATABASE_URL": REMOTE_URL,
    }
    assert any("SERVICE_DATABASE_URL" in issue for issue in guard_issues(values))
    with pytest.raises(DemoSeedRefused, match="Postgres"):
        seed_demo_account(settings_from_mapping(values))
