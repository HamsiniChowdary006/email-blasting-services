from datetime import timedelta
from pathlib import Path

from tests.fakes.auth_env import (
    CLIENT_EMAIL,
    IP,
    latest_code,
    login,
    make_auth_env,
)

from mailer.application.auth import (
    AuthFailureKind,
    login_available,
    logout,
    make_csrf_token,
    new_csrf_cookie_value,
    request_otp,
    session_id_hash,
    validate_session,
    verify_csrf,
    verify_otp,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.records import LicenseStatus
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter


def test_suspended_license_blocks_request_verify_and_existing_session(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        raw_session_id = login(env)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        env.sending.clock.value += timedelta(seconds=31)
        request_otp(env.deps, CLIENT_EMAIL, IP)
        pending_code = latest_code(env)
        env.sending.app_state.set_license(
            LicenseStatus.SUSPENDED, "unpaid", env.sending.clock.now()
        )
        available = login_available(env.deps)
        session_result = validate_session(env.deps, raw_session_id)
        stored = env.deps.sessions.get(session_id_hash(raw_session_id))
        verify_result = verify_otp(env.deps, CLIENT_EMAIL, pending_code, IP)
        messages_before = len(env.sending.gateway.messages)
        request_otp(env.deps, CLIENT_EMAIL, IP)
    finally:
        env.sending.database.close()

    assert available is False
    assert isinstance(session_result, Err)
    assert session_result.error.kind is AuthFailureKind.SUSPENDED
    assert stored is None
    assert isinstance(verify_result, Err)
    assert verify_result.error.kind is AuthFailureKind.SUSPENDED
    assert len(env.sending.gateway.messages) == messages_before


def test_session_idle_and_absolute_expiry(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        idle_session = login(env)
        env.sending.clock.value += timedelta(minutes=61)
        idle_result = validate_session(env.deps, idle_session)
        active_session = login(env)
        for _ in range(15):
            env.sending.clock.value += timedelta(minutes=30)
            active_result = validate_session(env.deps, active_session)
            assert isinstance(active_result, Ok)
        env.sending.clock.value += timedelta(minutes=31)
        absolute_result = validate_session(env.deps, active_session)
    finally:
        env.sending.database.close()

    assert isinstance(idle_result, Err)
    assert idle_result.error.kind is AuthFailureKind.SESSION_EXPIRED
    assert isinstance(absolute_result, Err)
    assert absolute_result.error.kind is AuthFailureKind.SESSION_EXPIRED


def test_logout_deletes_session_and_audits(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        raw_session_id = login(env)
        logout(env.deps, raw_session_id)
        result = validate_session(env.deps, raw_session_id)
        actions = [entry.action for entry in env.sending.audit.recent(10)]
    finally:
        env.sending.database.close()

    assert isinstance(result, Err)
    assert result.error.kind is AuthFailureKind.INVALID_SESSION
    assert "logout" in actions


def test_csrf_token_tampering_fails(tmp_path: Path) -> None:
    env = make_auth_env(tmp_path)
    try:
        cookie_value = new_csrf_cookie_value(env.deps)
        token = make_csrf_token(env.deps, cookie_value)
        tampered = ("0" if token[0] != "0" else "1") + token[1:]
        valid = verify_csrf(env.deps, cookie_value, token)
        tampered_ok = verify_csrf(env.deps, cookie_value, tampered)
        wrong_cookie_ok = verify_csrf(env.deps, "other-value", token)
        empty_ok = verify_csrf(env.deps, "", token)
    finally:
        env.sending.database.close()

    assert valid is True
    assert tampered_ok is False
    assert wrong_cookie_ok is False
    assert empty_ok is False


def test_single_process_rate_limiter_uses_a_sliding_window(
    tmp_path: Path,
) -> None:
    env = make_auth_env(tmp_path)
    try:
        limiter = SingleProcessRateLimiter(env.sending.clock)
        first = limiter.allow("key", 2, 60)
        second = limiter.allow("key", 2, 60)
        third = limiter.allow("key", 2, 60)
        env.sending.clock.value += timedelta(seconds=61)
        fourth = limiter.allow("key", 2, 60)
        other_key = limiter.allow("other", 2, 60)
    finally:
        env.sending.database.close()

    assert (first, second, third, fourth, other_key) == (
        True,
        True,
        False,
        True,
        True,
    )
