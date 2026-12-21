import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    business_name TEXT NOT NULL,
    business_email TEXT NOT NULL UNIQUE,
    sending_domain TEXT NOT NULL,
    intended_use TEXT NOT NULL,
    status TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 0,
    domain_verified INTEGER NOT NULL DEFAULT 0,
    domain_proof_value TEXT NOT NULL,
    account_token_hash TEXT NOT NULL,
    risk_score INTEGER,
    decision_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS otp_challenges (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    code_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    content BLOB NOT NULL,
    uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    account_id INTEGER,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS identity_sessions (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    provider_session_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL,
    document_type TEXT,
    name_match TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS licenses (
    token_id TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
"""


class ServiceDatabase:
    def __init__(self, path: Path) -> None:
        self.path = path
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(
            path, isolation_level=None, check_same_thread=False
        )
        self.connection.row_factory = sqlite3.Row
        self.lock = RLock()
        self.depth = 0
        self._configure()

    def _configure(self) -> None:
        with self.lock:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("PRAGMA foreign_keys=ON")
            self.connection.execute("PRAGMA busy_timeout=5000")
            self.connection.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            outer = self.depth == 0
            if outer:
                self.connection.execute("BEGIN IMMEDIATE")
            self.depth += 1
            try:
                yield
            except BaseException:
                self.depth -= 1
                if outer:
                    self.connection.execute("ROLLBACK")
                raise
            else:
                self.depth -= 1
                if outer:
                    self.connection.execute("COMMIT")

    def close(self) -> None:
        with self.lock:
            self.connection.close()
