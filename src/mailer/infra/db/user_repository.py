import sqlite3
from datetime import datetime

from mailer.domain.errors import Err, ProgrammerError
from mailer.domain.records import User, UserRole
from mailer.domain.values import EmailAddress, UserId, email_address
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import (
    parse_timestamp,
    required_timestamp,
    str_or_none,
    utc_timestamp,
)


class SqliteUserRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create(
        self,
        email: EmailAddress,
        role: UserRole,
        password_hash: str | None,
        now: datetime,
    ) -> UserId:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO users(email, role, password_hash, totp_secret, "
                "created_at, locked_until) VALUES (?, ?, ?, NULL, ?, NULL)",
                (email.value, role.value, password_hash, utc_timestamp(now)),
            )
        if cursor.lastrowid is None:
            raise ProgrammerError("User insert did not return an id.")
        return UserId(int(cursor.lastrowid))

    def get_by_email(self, email: EmailAddress) -> User | None:
        row = self.database.connection.execute(
            "SELECT id, email, role, password_hash, totp_secret, created_at, "
            "locked_until FROM users WHERE email = ?",
            (email.value,),
        ).fetchone()
        return user_from_row(row) if row is not None else None

    def get_by_id(self, user_id: UserId) -> User | None:
        row = self.database.connection.execute(
            "SELECT id, email, role, password_hash, totp_secret, created_at, "
            "locked_until FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()
        return user_from_row(row) if row is not None else None

    def set_locked_until(self, user_id: UserId, locked_until: datetime | None) -> None:
        value = utc_timestamp(locked_until) if locked_until is not None else None
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE users SET locked_until = ? WHERE id = ?",
                (value, int(user_id)),
            )

    def set_password_hash(self, user_id: UserId, password_hash: str | None) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (password_hash, int(user_id)),
            )


def user_from_row(row: sqlite3.Row) -> User:
    return User(
        UserId(int(row["id"])),
        stored_email(str(row["email"])),
        UserRole(str(row["role"])),
        str_or_none(row["password_hash"]),
        str_or_none(row["totp_secret"]),
        required_timestamp(str(row["created_at"])),
        parse_timestamp(str_or_none(row["locked_until"])),
    )


def stored_email(value: str) -> EmailAddress:
    result = email_address(value)
    if isinstance(result, Err):
        raise ProgrammerError("Stored user email is invalid.")
    return result.value
