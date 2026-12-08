from datetime import UTC, datetime, timedelta
from pathlib import Path

from mailer.domain.records import SessionRecord, UserRole
from mailer.domain.values import EmailAddress, SessionIdHash
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.otp_repository import SqliteOtpChallengeRepository
from mailer.infra.db.session_repository import SqliteSessionRepository
from mailer.infra.db.user_repository import SqliteUserRepository

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
CLIENT = EmailAddress("client@example.com")
DEVELOPER = EmailAddress("developer@example.com")
RECORDED_ATTEMPTS = 2


def make_database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    return database


def test_user_repository_round_trips_lockout_and_password(tmp_path: Path) -> None:
    database = make_database(tmp_path)
    try:
        users = SqliteUserRepository(database)
        user_id = users.create(CLIENT, UserRole.CLIENT, None, NOW)
        locked_until = NOW + timedelta(minutes=15)
        users.set_locked_until(user_id, locked_until)
        locked = users.get_by_email(CLIENT)
        users.set_locked_until(user_id, None)
        users.set_password_hash(user_id, "argon2-hash")
        updated = users.get_by_id(user_id)
        missing = users.get_by_email(DEVELOPER)
    finally:
        database.close()

    assert locked is not None
    assert locked.id == user_id
    assert locked.role is UserRole.CLIENT
    assert locked.locked_until == locked_until
    assert updated is not None
    assert updated.locked_until is None
    assert updated.password_hash == "argon2-hash"
    assert updated.created_at == NOW
    assert missing is None


def test_otp_repository_tracks_attempts_and_consumption(tmp_path: Path) -> None:
    database = make_database(tmp_path)
    try:
        users = SqliteUserRepository(database)
        otps = SqliteOtpChallengeRepository(database)
        user_id = users.create(CLIENT, UserRole.CLIENT, None, NOW)
        first = otps.create(user_id, "hash-one", NOW, NOW + timedelta(minutes=10))
        second = otps.create(
            user_id,
            "hash-two",
            NOW + timedelta(minutes=1),
            NOW + timedelta(minutes=11),
        )
        otps.record_attempt(second, RECORDED_ATTEMPTS, NOW + timedelta(minutes=2))
        latest = otps.latest_for_user(user_id)
        otps.consume(second, NOW + timedelta(minutes=3))
        consumed = otps.latest_for_user(user_id)
    finally:
        database.close()

    assert latest is not None
    assert latest.id == second
    assert latest.id != first
    assert latest.attempts == RECORDED_ATTEMPTS
    assert latest.last_attempt_at == NOW + timedelta(minutes=2)
    assert consumed is not None
    assert consumed.consumed_at == NOW + timedelta(minutes=3)


def test_session_repository_touches_and_deletes(tmp_path: Path) -> None:
    database = make_database(tmp_path)
    try:
        users = SqliteUserRepository(database)
        sessions = SqliteSessionRepository(database)
        user_id = users.create(CLIENT, UserRole.CLIENT, None, NOW)
        other_id = users.create(DEVELOPER, UserRole.DEVELOPER, "hash", NOW)
        first = SessionRecord(
            SessionIdHash("hash-one"), user_id, NOW, NOW, NOW + timedelta(hours=8)
        )
        second = SessionRecord(
            SessionIdHash("hash-two"), user_id, NOW, NOW, NOW + timedelta(hours=8)
        )
        other = SessionRecord(
            SessionIdHash("hash-three"), other_id, NOW, NOW, NOW + timedelta(hours=8)
        )
        sessions.create(first)
        sessions.create(second)
        sessions.create(other)
        sessions.touch(first.id_hash, NOW + timedelta(minutes=5))
        touched = sessions.get(first.id_hash)
        sessions.delete(second.id_hash)
        deleted = sessions.get(second.id_hash)
        sessions.delete_for_user(user_id)
        remaining = sessions.get(first.id_hash)
        kept = sessions.get(other.id_hash)
    finally:
        database.close()

    assert touched is not None
    assert touched.last_seen_at == NOW + timedelta(minutes=5)
    assert deleted is None
    assert remaining is None
    assert kept is not None
