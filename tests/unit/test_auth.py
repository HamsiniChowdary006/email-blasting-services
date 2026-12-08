from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from tests.fakes.auth_env import (
    CLIENT_EMAIL,
    FIRST_CODE,
    IP,
    OTHER_IP,
    WRONG_CODE,
    auth_config,
    latest_code,
    make_auth_env,
)
from tests.fakes.messages import address

from mailer.application.auth import (
    AuthFailureKind,
    ensure_client_user,
    make_csrf_token,
    otp_code_hash,
    request_otp,
    seed_developer_user,
    validate_session,
    verify_otp,
)
from mailer.domain.errors import Err, ErrorClass, Ok, SendError
from mailer.domain.records import UserRole

FOUR_ATTEMPTS_LEFT = 4
THREE_ATTEMPTS_LEFT = 3
LOCKOUT_MINUTES = 15
TWO_MESSAGES = 2
THREE_MESSAGES = 3
HASH_HEX_LENGTH = 64


def test_otp_login_happy_path_creates_session_and_audits_login(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        first_id = ensure_client_user(env.deps)
        second_id = ensure_client_user(env.deps)
        request_result = request_otp(env.deps, CLIENT_EMAIL, IP)
        code = latest_code(env)
        verify_result = verify_otp(env.deps, CLIENT_EMAIL, code, IP)
        assert isinstance(verify_result, Ok)
        grant = verify_result.value
        session_result = validate_session(env.deps, grant.raw_session_id)
        actions = [entry.action for entry in env.sending.audit.recent(10)]
        details = [entry.detail for entry in env.sending.audit.recent(10)]
    finally:
        env.sending.database.close()

    assert first_id == second_id
    assert isinstance(request_result, Ok)
    assert code == FIRST_CODE
    assert grant.user.email == address(CLIENT_EMAIL)
    assert grant.user.role is UserRole.CLIENT
    assert grant.csrf_token == make_csrf_token(env.deps, grant.raw_session_id)
    assert isinstance(session_result, Ok)
    assert session_result.value.user_id == first_id
    assert "login" in actions
    assert {"email": "c***@example.com"} in details
    assert all(CLIENT_EMAIL not in str(detail) for detail in details)


def test_otp_code_is_stored_only_as_a_hash(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        user_id = ensure_client_user(env.deps)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        challenge = env.deps.otps.latest_for_user(user_id)
    finally:
        env.sending.database.close()

    assert challenge is not None
    assert challenge.code_hash != FIRST_CODE
    assert FIRST_CODE not in challenge.code_hash
    assert len(challenge.code_hash) == HASH_HEX_LENGTH
    assert challenge.code_hash == otp_code_hash(env.deps, user_id, FIRST_CODE)


def test_wrong_code_decrements_attempts_left(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        first = verify_otp(env.deps, CLIENT_EMAIL, WRONG_CODE, IP)
        second = verify_otp(env.deps, CLIENT_EMAIL, WRONG_CODE, IP)
        challenge = env.deps.otps.latest_for_user(ensure_client_user(env.deps))
    finally:
        env.sending.database.close()

    assert isinstance(first, Err)
    assert first.error.kind is AuthFailureKind.INVALID_CODE
    assert first.error.attempts_left == FOUR_ATTEMPTS_LEFT
    assert isinstance(second, Err)
    assert second.error.attempts_left == THREE_ATTEMPTS_LEFT
    assert challenge is not None
    assert challenge.attempts == TWO_MESSAGES
    assert challenge.last_attempt_at is not None


def test_expired_code_is_rejected_and_consumed(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        env.sending.clock.value += timedelta(minutes=11)
        expired = verify_otp(env.deps, CLIENT_EMAIL, FIRST_CODE, IP)
        again = verify_otp(env.deps, CLIENT_EMAIL, FIRST_CODE, IP)
        challenge = env.deps.otps.latest_for_user(ensure_client_user(env.deps))
    finally:
        env.sending.database.close()

    assert isinstance(expired, Err)
    assert expired.error.kind is AuthFailureKind.EXPIRED
    assert isinstance(again, Err)
    assert again.error.kind is AuthFailureKind.NO_CHALLENGE
    assert challenge is not None
    assert challenge.consumed_at is not None


def test_lockout_after_max_attempts_and_unlock_after_lockout(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        results = [verify_otp(env.deps, CLIENT_EMAIL, WRONG_CODE, IP) for _ in range(5)]
        user = env.deps.users.get_by_email(address(CLIENT_EMAIL))
        messages_before = len(env.sending.gateway.messages)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        locked_verify = verify_otp(env.deps, CLIENT_EMAIL, FIRST_CODE, IP)
        env.sending.clock.value += timedelta(minutes=16)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        unlocked = verify_otp(env.deps, CLIENT_EMAIL, latest_code(env), IP)
        cleared = env.deps.users.get_by_email(address(CLIENT_EMAIL))
    finally:
        env.sending.database.close()

    assert isinstance(results[-1], Err)
    assert results[-1].error.kind is AuthFailureKind.LOCKED
    assert results[-1].error.retry_minutes == LOCKOUT_MINUTES
    assert user is not None
    assert user.locked_until is not None
    assert len(env.sending.gateway.messages) == messages_before + 1
    assert isinstance(locked_verify, Err)
    assert locked_verify.error.kind is AuthFailureKind.LOCKED
    assert isinstance(unlocked, Ok)
    assert cleared is not None
    assert cleared.locked_until is None


def test_resend_cooldown_blocks_second_code_for_30_seconds(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        env.sending.clock.value += timedelta(seconds=10)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        during_cooldown = len(env.sending.gateway.messages)
        env.sending.clock.value += timedelta(seconds=21)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        after_cooldown = len(env.sending.gateway.messages)
    finally:
        env.sending.database.close()

    assert during_cooldown == 1
    assert after_cooldown == TWO_MESSAGES


def test_unknown_and_invalid_emails_get_generic_ok_without_send(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        seed_developer_user(
            env.deps.users,
            address(CLIENT_EMAIL),
            "argon2-hash",
            env.sending.clock.now(),
        )
        results = [
            request_otp(env.deps, "unknown@example.com", IP),
            request_otp(env.deps, "not-an-email", IP),
            request_otp(env.deps, "developer@example.com", IP),
            request_otp(env.deps, "", IP),
        ]
        challenge_count = env.sending.database.connection.execute(
            "SELECT COUNT(*) AS total FROM otp_challenges"
        ).fetchone()
    finally:
        env.sending.database.close()

    assert all(isinstance(result, Ok) for result in results)
    assert env.sending.gateway.messages == []
    assert challenge_count is not None
    assert int(challenge_count["total"]) == 0


def test_ip_rate_limit_blocks_otp_sends(tmp_path: Path) -> None:
    config = replace(auth_config(), otp_request_ip_limit=2)
    env = make_auth_env(tmp_path, config)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        env.sending.clock.value += timedelta(seconds=31)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        env.sending.clock.value += timedelta(seconds=31)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        limited = len(env.sending.gateway.messages)
        request_otp(env.deps, CLIENT_EMAIL, OTHER_IP)
        other_ip = len(env.sending.gateway.messages)
    finally:
        env.sending.database.close()

    assert limited == TWO_MESSAGES
    assert other_ip == THREE_MESSAGES


def test_verify_ip_rate_limit_locks_out(tmp_path: Path) -> None:
    config = replace(auth_config(), otp_verify_ip_limit=3)
    env = make_auth_env(tmp_path, config)
    try:
        request_otp(env.deps, CLIENT_EMAIL, IP)
        for _ in range(3):
            verify_otp(env.deps, CLIENT_EMAIL, WRONG_CODE, IP)
        result = verify_otp(env.deps, CLIENT_EMAIL, FIRST_CODE, IP)
    finally:
        env.sending.database.close()

    assert isinstance(result, Err)
    assert result.error.kind is AuthFailureKind.LOCKED


def test_gateway_failure_is_audited_and_still_generic(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        env.sending.gateway.fail_next(
            SendError(ErrorClass.TRANSIENT, "throttled", "Slow down.")
        )
        result = request_otp(env.deps, CLIENT_EMAIL, IP)
        entries = env.sending.audit.recent(5)
        challenge = env.deps.otps.latest_for_user(ensure_client_user(env.deps))
    finally:
        env.sending.database.close()

    assert isinstance(result, Ok)
    assert entries[0].action == "otp_send_failed"
    assert entries[0].detail == {"code": "throttled", "email": "c***@example.com"}
    assert challenge is not None


def test_developer_seeding_updates_password_hash(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        now = env.sending.clock.now()
        empty = seed_developer_user(env.deps.users, address(CLIENT_EMAIL), "", now)
        first = seed_developer_user(
            env.deps.users, address(CLIENT_EMAIL), "hash-one", now
        )
        second = seed_developer_user(
            env.deps.users, address(CLIENT_EMAIL), "hash-two", now
        )
        developer = env.deps.users.get_by_email(address("developer@example.com"))
    finally:
        env.sending.database.close()

    assert empty is None
    assert first is not None
    assert first == second
    assert developer is not None
    assert developer.role is UserRole.DEVELOPER
    assert developer.password_hash == "hash-two"


def test_verify_without_challenge_is_generic(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        result = verify_otp(env.deps, CLIENT_EMAIL, FIRST_CODE, IP)
    finally:
        env.sending.database.close()

    assert isinstance(result, Err)
    assert result.error.kind is AuthFailureKind.NO_CHALLENGE
