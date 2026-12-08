import sqlite3
from datetime import datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.records import OtpChallenge
from mailer.domain.values import OtpChallengeId, UserId
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import (
    parse_timestamp,
    required_timestamp,
    str_or_none,
    utc_timestamp,
)


class SqliteOtpChallengeRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create(
        self,
        user_id: UserId,
        code_hash: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> OtpChallengeId:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO otp_challenges(user_id, code_hash, created_at, "
                "expires_at, attempts, consumed_at, last_attempt_at) "
                "VALUES (?, ?, ?, ?, 0, NULL, NULL)",
                (
                    int(user_id),
                    code_hash,
                    utc_timestamp(created_at),
                    utc_timestamp(expires_at),
                ),
            )
        if cursor.lastrowid is None:
            raise ProgrammerError("OTP challenge insert did not return an id.")
        return OtpChallengeId(int(cursor.lastrowid))

    def latest_for_user(self, user_id: UserId) -> OtpChallenge | None:
        row = self.database.connection.execute(
            "SELECT id, user_id, code_hash, created_at, expires_at, attempts, "
            "consumed_at, last_attempt_at FROM otp_challenges "
            "WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (int(user_id),),
        ).fetchone()
        return challenge_from_row(row) if row is not None else None

    def record_attempt(
        self,
        challenge_id: OtpChallengeId,
        attempts: int,
        last_attempt_at: datetime,
    ) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE otp_challenges SET attempts = ?, last_attempt_at = ? "
                "WHERE id = ?",
                (attempts, utc_timestamp(last_attempt_at), int(challenge_id)),
            )

    def consume(self, challenge_id: OtpChallengeId, consumed_at: datetime) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE otp_challenges SET consumed_at = ? WHERE id = ?",
                (utc_timestamp(consumed_at), int(challenge_id)),
            )


def challenge_from_row(row: sqlite3.Row) -> OtpChallenge:
    return OtpChallenge(
        OtpChallengeId(int(row["id"])),
        UserId(int(row["user_id"])),
        str(row["code_hash"]),
        required_timestamp(str(row["created_at"])),
        required_timestamp(str(row["expires_at"])),
        int(row["attempts"]),
        parse_timestamp(str_or_none(row["consumed_at"])),
        parse_timestamp(str_or_none(row["last_attempt_at"])),
    )
