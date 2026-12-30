import base64
import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook  # type: ignore[import-untyped]
from tools.verify_bundle import bundle_problems

from mailer.domain.errors import Err
from mailer.domain.import_types import ImportLimits
from mailer.infra.db.backup_snapshot import (
    BackupSnapshotError,
    export_snapshot,
    restore_snapshot,
)
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.files.csv_reader import CsvRecipientReader
from mailer.infra.files.xlsx_reader import XlsxRecipientReader
from mailer.infra.system.account_service import parse_response
from mailer.infra.system.encrypted_backup import (
    BackupDecryptError,
    decrypt_backup,
    encrypt_backup,
)
from mailer.infra.system.license_token import Ed25519LicenseVerifier

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
STAMP = "2026-12-30T12:00:00+00:00"
PASSPHRASE = "correct horse battery staple"
HTTP_OK = 200
HTTP_FORBIDDEN = 403
EXPECTED_DAILY_CAP = 300


def migrated(tmp_path: Path) -> Database:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    return database


def seed(database: Database) -> None:
    connection = database.connection
    connection.execute(
        "INSERT INTO user_config(id, business_name, business_domain, from_name, "
        "from_address, reply_to_address, postal_address, daily_cap, ses_region, "
        "ses_access_key_id, updated_at) VALUES (1, 'Acme Traders', "
        "'acme.example', 'Acme Traders', 'hello@acme.example', "
        "'hello@acme.example', '1 Main Street', 300, 'ap-south-1', '', ?)",
        (STAMP,),
    )
    connection.execute(
        "INSERT INTO campaigns(id, created_at, name, source_filename, "
        "subject_snapshot, body_snapshot, status, total) VALUES "
        "(1, ?, 'Launch', 'list.csv', 'Hi', 'Body', 'scheduled', 3)",
        (STAMP,),
    )
    rows = (
        (1, "sent@x.example", "sent", STAMP),
        (2, "review@x.example", "needs_review", STAMP),
        (3, "pending@x.example", "pending", None),
    )
    for row_id, email, status, claimed in rows:
        connection.execute(
            "INSERT INTO recipients(id, campaign_id, email, list_type, status, "
            "claimed_at, sent_at) VALUES (?, 1, ?, 'opt_in', ?, ?, ?)",
            (row_id, email, status, claimed, claimed),
        )
    connection.execute(
        "INSERT INTO send_attempts(id, recipient_id, started_at, outcome) "
        "VALUES (1, 1, ?, 'sent')",
        (STAMP,),
    )
    connection.execute(
        "INSERT INTO import_skips(id, campaign_id, row_number, email_text, "
        "reason, detail) VALUES (1, 1, 2, 'bad', 'invalid_email', 'bad')",
    )
    connection.execute(
        "INSERT INTO suppressions(email, reason, created_at, source_campaign_id) "
        "VALUES ('gone@x.example', 'unsubscribed', ?, 1)",
        (STAMP,),
    )


def test_restore_preserves_sent_suppressions_and_clamps_cap(
    tmp_path: Path,
) -> None:
    database = migrated(tmp_path)
    try:
        seed(database)
        snapshot = export_snapshot(database)
        snapshot["user_config"][0]["daily_cap"] = 500
        for recipient in snapshot["recipients"]:
            recipient["status"] = "pending"
            recipient["claimed_at"] = None
        snapshot["suppressions"] = []
        restore_snapshot(database, snapshot)
        rows = database.connection.execute(
            "SELECT email, status, claimed_at FROM recipients ORDER BY id"
        ).fetchall()
        assert [(row["email"], row["status"]) for row in rows] == [
            ("sent@x.example", "sent"),
            ("review@x.example", "needs_review"),
            ("pending@x.example", "pending"),
        ]
        assert rows[0]["claimed_at"] == STAMP
        assert rows[1]["claimed_at"] == STAMP
        suppressed = database.connection.execute(
            "SELECT email FROM suppressions"
        ).fetchall()
        assert [row["email"] for row in suppressed] == ["gone@x.example"]
        cap = database.connection.execute(
            "SELECT daily_cap FROM user_config WHERE id = 1"
        ).fetchone()
        assert cap is not None and cap["daily_cap"] == EXPECTED_DAILY_CAP
        campaign = database.connection.execute(
            "SELECT status FROM campaigns WHERE id = 1"
        ).fetchone()
        assert campaign is not None and campaign["status"] == "paused"
        attempts = database.connection.execute(
            "SELECT COUNT(*) AS n FROM send_attempts"
        ).fetchone()
        skips = database.connection.execute(
            "SELECT COUNT(*) AS n FROM import_skips"
        ).fetchone()
        assert attempts is not None and attempts["n"] == 0
        assert skips is not None and skips["n"] == 0
    finally:
        database.close()


def test_restore_rejects_impersonation_config(tmp_path: Path) -> None:
    database = migrated(tmp_path)
    try:
        seed(database)
        snapshot = export_snapshot(database)
        snapshot["user_config"][0]["business_name"] = "Reserve Bank of India"
        snapshot["user_config"][0]["from_name"] = "Reserve Bank of India"
        with pytest.raises(BackupSnapshotError):
            restore_snapshot(database, snapshot)
        row = database.connection.execute(
            "SELECT business_name FROM user_config WHERE id = 1"
        ).fetchone()
        assert row is not None and row["business_name"] == "Acme Traders"
    finally:
        database.close()


def test_csv_column_cap() -> None:
    header = ",".join(f"c{index}" for index in range(65))
    result = CsvRecipientReader().read(
        f"{header}\na@x.example\n".encode(), ImportLimits()
    )
    assert isinstance(result, Err)


def test_xlsx_scanned_row_cap_counts_empty_rows() -> None:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["email"])
    for _ in range(2000):
        sheet.append([None])
    sheet.append(["a@x.example"])
    buffer = BytesIO()
    workbook.save(buffer)
    result = XlsxRecipientReader().read(buffer.getvalue(), ImportLimits(max_rows=10))
    assert isinstance(result, Err)


def test_licence_timestamp_bounds_reject_huge_values() -> None:
    def encode(payload: dict[str, object]) -> str:
        raw = json.dumps(payload).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    header = encode({"alg": "EdDSA", "typ": "JWT"})
    payload = encode(
        {
            "sub": "7",
            "domain": "acme.example",
            "iat": 99999999999999999,
            "exp": 99999999999999999,
            "jti": "x",
        }
    )
    result = Ed25519LicenseVerifier().verify(
        bytes(32), f"{header}.{payload}.{'A' * 86}", NOW
    )
    assert isinstance(result, Err)


def test_account_service_response_cap_and_recursion() -> None:
    assert isinstance(
        parse_response(200, b'{"x": "' + b"a" * (1024 * 1024) + b'"}'), Err
    )
    nested = b"[" * 5000 + b"]" * 5000
    assert isinstance(parse_response(200, nested), Err)


def test_backup_envelope_strict_and_passphrase_cap() -> None:
    blob = encrypt_backup(b"payload", PASSPHRASE, salt=b"s" * 16, nonce=b"n" * 12)
    envelope = json.loads(blob.decode())
    envelope["extra"] = True
    with pytest.raises(BackupDecryptError):
        decrypt_backup(json.dumps(envelope).encode(), PASSPHRASE)
    envelope = json.loads(blob.decode())
    envelope["version"] = True
    with pytest.raises(BackupDecryptError):
        decrypt_backup(json.dumps(envelope).encode(), PASSPHRASE)
    with pytest.raises(ValueError, match="256"):
        encrypt_backup(b"payload", "x" * 257, salt=b"s" * 16, nonce=b"n" * 12)
    with pytest.raises(BackupDecryptError):
        decrypt_backup(blob, "x" * 257)


def test_verify_bundle_rejects_secret_files_and_content(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "app.exe").write_bytes(b"MZ")
    assert bundle_problems(bundle) == []
    for name in (
        ".env.production",
        "secrets.json",
        "data.db",
        "key.dpapi",
        "cert.pem",
        "key.key",
        "cert.p12",
    ):
        (bundle / name).write_bytes(b"x")
    (bundle / "config.txt").write_text(
        "aws_access_key_id = AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8"
    )
    problems = bundle_problems(bundle)
    joined = "\n".join(problems)
    for name in (
        ".env.production",
        "secrets.json",
        "data.db",
        "key.dpapi",
        "cert.pem",
        "key.key",
        "cert.p12",
        "config.txt",
    ):
        assert name in joined


def test_local_host_and_origin_allowlist() -> None:
    import asyncio

    from mailer.web.security import LocalHostMiddleware

    async def app(scope: object, receive: object, send: object) -> None:
        sender = send
        assert callable(sender)
        await sender({"type": "http.response.start", "status": 200, "headers": []})
        await sender({"type": "http.response.body", "body": b"ok"})

    async def call(host: str, origin: str, method: str = "POST") -> int:
        from starlette.types import Message

        messages: list[Message] = []

        async def receive() -> Message:
            return {"type": "http.request", "body": b""}

        async def send(message: Message) -> None:
            messages.append(message)

        headers = [(b"host", host.encode())]
        if origin:
            headers.append((b"origin", origin.encode()))
        scope = {"type": "http", "method": method, "path": "/", "headers": headers}
        await LocalHostMiddleware(app)(scope, receive, send)
        status = messages[0]["status"]
        assert isinstance(status, int)
        return status

    assert asyncio.run(call("127.0.0.1:8123", "http://127.0.0.1:8123")) == HTTP_OK
    assert asyncio.run(call("localhost:8123", "")) == HTTP_OK
    assert asyncio.run(call("evil.example", "")) == HTTP_FORBIDDEN
    assert asyncio.run(call("127.0.0.1.evil.example", "")) == HTTP_FORBIDDEN
    assert asyncio.run(call("127.0.0.1:8123", "https://evil.example")) == HTTP_FORBIDDEN
    assert asyncio.run(call("127.0.0.1:8123", "http://localhost:8123")) == HTTP_OK
