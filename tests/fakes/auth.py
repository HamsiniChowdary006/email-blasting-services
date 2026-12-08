from dataclasses import replace
from datetime import datetime, timedelta

from mailer.domain.records import OtpChallenge, SessionRecord, User, UserRole
from mailer.domain.values import (
    EmailAddress,
    OtpChallengeId,
    SessionIdHash,
    UserId,
)


class FakeUserRepository:
    def __init__(self) -> None:
        self.users: dict[UserId, User] = {}
        self.next_id = 1

    def create(
        self,
        email: EmailAddress,
        role: UserRole,
        password_hash: str | None,
        now: datetime,
    ) -> UserId:
        user_id = UserId(self.next_id)
        self.next_id += 1
        self.users[user_id] = User(user_id, email, role, password_hash, None, now, None)
        return user_id

    def get_by_email(self, email: EmailAddress) -> User | None:
        return next((user for user in self.users.values() if user.email == email), None)

    def get_by_id(self, user_id: UserId) -> User | None:
        return self.users.get(user_id)

    def set_locked_until(self, user_id: UserId, locked_until: datetime | None) -> None:
        self.users[user_id] = replace(self.users[user_id], locked_until=locked_until)

    def set_password_hash(self, user_id: UserId, password_hash: str | None) -> None:
        self.users[user_id] = replace(self.users[user_id], password_hash=password_hash)


class FakeOtpChallengeRepository:
    def __init__(self) -> None:
        self.challenges: dict[OtpChallengeId, OtpChallenge] = {}
        self.next_id = 1

    def create(
        self,
        user_id: UserId,
        code_hash: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> OtpChallengeId:
        challenge_id = OtpChallengeId(self.next_id)
        self.next_id += 1
        self.challenges[challenge_id] = OtpChallenge(
            challenge_id, user_id, code_hash, created_at, expires_at, 0, None, None
        )
        return challenge_id

    def latest_for_user(self, user_id: UserId) -> OtpChallenge | None:
        matches = [
            challenge
            for challenge in self.challenges.values()
            if challenge.user_id == user_id
        ]
        if not matches:
            return None
        return max(matches, key=lambda challenge: (challenge.created_at, challenge.id))

    def record_attempt(
        self,
        challenge_id: OtpChallengeId,
        attempts: int,
        last_attempt_at: datetime,
    ) -> None:
        self.challenges[challenge_id] = replace(
            self.challenges[challenge_id],
            attempts=attempts,
            last_attempt_at=last_attempt_at,
        )

    def consume(self, challenge_id: OtpChallengeId, consumed_at: datetime) -> None:
        self.challenges[challenge_id] = replace(
            self.challenges[challenge_id], consumed_at=consumed_at
        )


class FakeSessionRepository:
    def __init__(self) -> None:
        self.sessions: dict[SessionIdHash, SessionRecord] = {}

    def create(self, record: SessionRecord) -> None:
        self.sessions[record.id_hash] = record

    def get(self, id_hash: SessionIdHash) -> SessionRecord | None:
        return self.sessions.get(id_hash)

    def touch(self, id_hash: SessionIdHash, last_seen_at: datetime) -> None:
        record = self.sessions.get(id_hash)
        if record is not None:
            self.sessions[id_hash] = replace(record, last_seen_at=last_seen_at)

    def delete(self, id_hash: SessionIdHash) -> None:
        self.sessions.pop(id_hash, None)

    def delete_for_user(self, user_id: UserId) -> None:
        self.sessions = {
            key: record
            for key, record in self.sessions.items()
            if record.user_id != user_id
        }


class FakeRateLimiter:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.hits: dict[str, list[datetime]] = {}

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        window_start = self.now - timedelta(seconds=window_seconds)
        recent = [hit for hit in self.hits.get(key, []) if hit > window_start]
        if len(recent) >= limit:
            self.hits[key] = recent
            return False
        recent.append(self.now)
        self.hits[key] = recent
        return True
