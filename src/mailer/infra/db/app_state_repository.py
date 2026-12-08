import sqlite3
from datetime import date, datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.records import AppState, LicenseStatus
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import (
    parse_timestamp,
    str_or_none,
    utc_timestamp,
)


class SqliteAppStateRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self) -> AppState:
        row = self.database.connection.execute(
            "SELECT paused, paused_by_guard, license_status, "
            "license_changed_at, license_reason, first_send_day "
            "FROM app_state WHERE id = 1"
        ).fetchone()
        if row is None:
            raise ProgrammerError("App state singleton row is missing.")
        return app_state_from_row(row)

    def set_paused(self, paused: bool) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE app_state SET paused = ? WHERE id = 1",
                (1 if paused else 0,),
            )

    def set_paused_by_guard(self, paused: bool) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE app_state SET paused_by_guard = ? WHERE id = 1",
                (1 if paused else 0,),
            )

    def set_license(
        self, status: LicenseStatus, reason: str | None, now: datetime
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE app_state SET license_status = ?, license_reason = ?, "
                "license_changed_at = ? WHERE id = 1",
                (status.value, reason, utc_timestamp(now)),
            )

    def set_first_send_day(self, day: date) -> bool:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "UPDATE app_state SET first_send_day = ? "
                "WHERE id = 1 AND first_send_day IS NULL",
                (day.isoformat(),),
            )
        return cursor.rowcount == 1


def app_state_from_row(row: sqlite3.Row) -> AppState:
    return AppState(
        int(row["paused"]) == 1,
        int(row["paused_by_guard"]) == 1,
        LicenseStatus(str(row["license_status"])),
        parse_timestamp(str_or_none(row["license_changed_at"])),
        str_or_none(row["license_reason"]),
        date_or_none(row["first_send_day"]),
    )


def date_or_none(value: object) -> date | None:
    return date.fromisoformat(str(value)) if value is not None else None
