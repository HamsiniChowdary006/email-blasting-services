import sqlite3
from typing import Final

from mailer.domain.errors import Err
from mailer.domain.user_config import (
    UserConfigDraft,
    identity_field_errors,
    parse_user_config,
)
from mailer.infra.db.database import Database

TABLE_COLUMNS: Final[dict[str, tuple[str, ...]]] = {
    "user_config": (
        "id",
        "business_name",
        "business_domain",
        "from_name",
        "from_address",
        "reply_to_address",
        "postal_address",
        "daily_cap",
        "ses_region",
        "ses_access_key_id",
        "updated_at",
    ),
    "template": ("id", "subject", "body_text", "updated_at"),
    "campaigns": (
        "id",
        "created_at",
        "name",
        "source_filename",
        "subject_snapshot",
        "body_snapshot",
        "status",
        "total",
    ),
    "recipients": (
        "id",
        "campaign_id",
        "email",
        "first_name",
        "last_name",
        "company",
        "list_type",
        "status",
        "send_at",
        "claimed_at",
        "attempt_count",
        "last_error_code",
        "provider_message_id",
        "sent_at",
    ),
    "suppressions": ("email", "reason", "created_at", "source_campaign_id"),
    "ses_wizard_state": (
        "id",
        "current_step",
        "region",
        "sending_subdomain",
        "test_inbox",
        "website_url",
        "production_requested_at",
        "simulator_success_at",
        "simulator_bounce_at",
        "simulator_complaint_at",
        "simulator_error_code",
        "updated_at",
    ),
}
DELETE_ORDER = (
    "recipients",
    "campaigns",
    "template",
    "user_config",
    "ses_wizard_state",
)
INSERT_ORDER = (
    "user_config",
    "template",
    "campaigns",
    "recipients",
    "suppressions",
    "ses_wizard_state",
)
MAX_ROWS_PER_TABLE = 100000
MAX_DAILY_CAP = 300

Snapshot = dict[str, list[dict[str, str | int | None]]]


class BackupSnapshotError(ValueError):
    pass


def export_snapshot(database: Database) -> Snapshot:
    snapshot: Snapshot = {}
    with database.lock:
        for table, columns in TABLE_COLUMNS.items():
            rows = _select(database, table)
            snapshot[table] = [
                {column: _cell(row[column]) for column in columns} for row in rows
            ]
    return snapshot


def restore_snapshot(database: Database, snapshot: object) -> None:
    tables = _validated(snapshot)
    _reject_impersonation(tables)
    try:
        with database.transaction():
            preserved = _preserved_recipients(database)
            existing_suppressions = _existing_suppressions(database)
            campaign_ids = {row["id"] for row in tables["campaigns"]}
            database.connection.execute(
                "UPDATE suppressions SET source_campaign_id = NULL"
            )
            database.connection.execute("DELETE FROM send_attempts")
            database.connection.execute("DELETE FROM import_skips")
            for table in DELETE_ORDER:
                _delete(database, table)
            for table in INSERT_ORDER:
                _insert(database, table, tables[table])
            _relink_suppressions(database, existing_suppressions, campaign_ids)
            database.connection.execute(
                "UPDATE campaigns SET status = 'paused' "
                "WHERE status IN ('scheduled', 'draft')"
            )
            database.connection.execute(
                "UPDATE recipients SET status = 'pending', send_at = NULL, "
                "claimed_at = NULL WHERE status = 'scheduled'"
            )
            database.connection.execute(
                "UPDATE recipients SET status = 'needs_review' WHERE status = 'sending'"
            )
            _restore_preserved(database, preserved, campaign_ids)
    except sqlite3.Error as error:
        raise BackupSnapshotError("Backup data is not valid.") from error


def _preserved_recipients(
    database: Database,
) -> list[dict[str, str | int | None]]:
    rows = database.connection.execute(
        "SELECT id, campaign_id, email, first_name, last_name, company, "
        "list_type, status, send_at, claimed_at, attempt_count, "
        "last_error_code, provider_message_id, sent_at FROM recipients "
        "WHERE status IN ('sent', 'needs_review')"
    ).fetchall()
    columns = TABLE_COLUMNS["recipients"]
    return [{column: _cell(row[column]) for column in columns} for row in rows]


def _existing_suppressions(
    database: Database,
) -> list[tuple[str, int | None]]:
    rows = database.connection.execute(
        "SELECT email, source_campaign_id FROM suppressions"
    ).fetchall()
    return [(str(row["email"]), row["source_campaign_id"]) for row in rows]


def _relink_suppressions(
    database: Database,
    existing: list[tuple[str, int | None]],
    campaign_ids: set[str | int | None],
) -> None:
    for email, source in existing:
        if source is not None and source in campaign_ids:
            database.connection.execute(
                "UPDATE suppressions SET source_campaign_id = ? WHERE email = ?",
                (source, email),
            )


def _restore_preserved(
    database: Database,
    preserved: list[dict[str, str | int | None]],
    campaign_ids: set[str | int | None],
) -> None:
    for row in preserved:
        cursor = database.connection.execute(
            "UPDATE recipients SET status = ?, claimed_at = ? "
            "WHERE campaign_id = ? AND email = ?",
            (row["status"], row["claimed_at"], row["campaign_id"], row["email"]),
        )
        if cursor.rowcount == 0 and row["campaign_id"] in campaign_ids:
            database.connection.execute(
                "INSERT INTO recipients(campaign_id, email, first_name, "
                "last_name, company, list_type, status, send_at, claimed_at, "
                "attempt_count, last_error_code, provider_message_id, sent_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["campaign_id"],
                    row["email"],
                    row["first_name"],
                    row["last_name"],
                    row["company"],
                    row["list_type"],
                    row["status"],
                    row["send_at"],
                    row["claimed_at"],
                    row["attempt_count"],
                    row["last_error_code"],
                    row["provider_message_id"],
                    row["sent_at"],
                ),
            )


def _reject_impersonation(tables: Snapshot) -> None:
    for row in tables["user_config"]:
        draft = UserConfigDraft(
            business_name=_text(row, "business_name"),
            business_domain=_text(row, "business_domain"),
            from_name=_text(row, "from_name"),
            from_address=_text(row, "from_address"),
            reply_to_address=_text(row, "reply_to_address"),
            postal_address=_text(row, "postal_address"),
            daily_cap=str(row["daily_cap"]),
            ses_region=_text(row, "ses_region"),
            ses_access_key_id=_text(row, "ses_access_key_id"),
        )
        parsed = parse_user_config(draft)
        if isinstance(parsed, Err) or identity_field_errors(parsed.value):
            raise BackupSnapshotError("Backup data is not valid.")


def _text(row: dict[str, str | int | None], column: str) -> str:
    value = row[column]
    if not isinstance(value, str):
        raise BackupSnapshotError("Backup data is not valid.")
    return value


def _insert(
    database: Database, table: str, rows: list[dict[str, str | int | None]]
) -> None:
    columns = TABLE_COLUMNS[table]
    values = [tuple(row[column] for column in columns) for row in rows]
    _executemany(database, table, values)


def _validated(snapshot: object) -> Snapshot:
    if not isinstance(snapshot, dict) or set(snapshot) != set(TABLE_COLUMNS):
        raise BackupSnapshotError("Backup data is not valid.")
    tables = {
        table: _rows(snapshot[table], TABLE_COLUMNS[table]) for table in TABLE_COLUMNS
    }
    for row in tables["user_config"]:
        cap = row["daily_cap"]
        if not isinstance(cap, int):
            raise BackupSnapshotError("Backup data is not valid.")
        row["daily_cap"] = min(max(cap, 1), MAX_DAILY_CAP)
    return tables


def _rows(value: object, columns: tuple[str, ...]) -> list[dict[str, str | int | None]]:
    if not isinstance(value, list) or len(value) > MAX_ROWS_PER_TABLE:
        raise BackupSnapshotError("Backup data is not valid.")
    rows: list[dict[str, str | int | None]] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != set(columns):
            raise BackupSnapshotError("Backup data is not valid.")
        rows.append({column: _cell(item[column]) for column in columns})
    return rows


def _cell(value: object) -> str | int | None:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise BackupSnapshotError("Backup data is not valid.")


def _select(database: Database, table: str) -> list[sqlite3.Row]:
    match table:
        case "user_config":
            return database.connection.execute(
                "SELECT id, business_name, business_domain, from_name, "
                "from_address, reply_to_address, postal_address, daily_cap, "
                "ses_region, ses_access_key_id, updated_at FROM user_config"
            ).fetchall()
        case "template":
            return database.connection.execute(
                "SELECT id, subject, body_text, updated_at FROM template"
            ).fetchall()
        case "campaigns":
            return database.connection.execute(
                "SELECT id, created_at, name, source_filename, subject_snapshot, "
                "body_snapshot, status, total FROM campaigns"
            ).fetchall()
        case "recipients":
            return database.connection.execute(
                "SELECT id, campaign_id, email, first_name, last_name, company, "
                "list_type, status, send_at, claimed_at, attempt_count, "
                "last_error_code, provider_message_id, sent_at FROM recipients"
            ).fetchall()
        case "suppressions":
            return database.connection.execute(
                "SELECT email, reason, created_at, source_campaign_id FROM suppressions"
            ).fetchall()
        case "ses_wizard_state":
            return database.connection.execute(
                "SELECT id, current_step, region, sending_subdomain, test_inbox, "
                "website_url, production_requested_at, simulator_success_at, "
                "simulator_bounce_at, simulator_complaint_at, "
                "simulator_error_code, updated_at FROM ses_wizard_state"
            ).fetchall()
        case _:
            raise BackupSnapshotError("Backup data is not valid.")


def _delete(database: Database, table: str) -> None:
    match table:
        case "user_config":
            database.connection.execute("DELETE FROM user_config")
        case "template":
            database.connection.execute("DELETE FROM template")
        case "campaigns":
            database.connection.execute("DELETE FROM campaigns")
        case "recipients":
            database.connection.execute("DELETE FROM recipients")
        case "suppressions":
            database.connection.execute("DELETE FROM suppressions")
        case "ses_wizard_state":
            database.connection.execute("DELETE FROM ses_wizard_state")
        case _:
            raise BackupSnapshotError("Backup data is not valid.")


def _executemany(
    database: Database, table: str, values: list[tuple[str | int | None, ...]]
) -> None:
    match table:
        case "user_config":
            database.connection.executemany(
                "INSERT INTO user_config(id, business_name, business_domain, "
                "from_name, from_address, reply_to_address, postal_address, "
                "daily_cap, ses_region, ses_access_key_id, updated_at) VALUES (?, "
                "?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        case "template":
            database.connection.executemany(
                "INSERT INTO template(id, subject, body_text, updated_at) VALUES "
                "(?, ?, ?, ?)",
                values,
            )
        case "campaigns":
            database.connection.executemany(
                "INSERT INTO campaigns(id, created_at, name, source_filename, "
                "subject_snapshot, body_snapshot, status, total) VALUES (?, ?, ?, "
                "?, ?, ?, ?, ?)",
                values,
            )
        case "recipients":
            database.connection.executemany(
                "INSERT INTO recipients(id, campaign_id, email, first_name, "
                "last_name, company, list_type, status, send_at, claimed_at, "
                "attempt_count, last_error_code, provider_message_id, sent_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        case "suppressions":
            database.connection.executemany(
                "INSERT OR IGNORE INTO suppressions(email, reason, created_at, "
                "source_campaign_id) VALUES (?, ?, ?, ?)",
                values,
            )
        case "ses_wizard_state":
            database.connection.executemany(
                "INSERT INTO ses_wizard_state(id, current_step, region, "
                "sending_subdomain, test_inbox, website_url, "
                "production_requested_at, simulator_success_at, "
                "simulator_bounce_at, simulator_complaint_at, "
                "simulator_error_code, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?, ?)",
                values,
            )
        case _:
            raise BackupSnapshotError("Backup data is not valid.")
