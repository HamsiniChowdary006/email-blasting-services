import base64
import hashlib
import hmac
from datetime import datetime, timedelta

from mailer.application.auth_types import (
    CSRF_TOKEN_BYTES,
    OTP_SUBJECT,
    SECONDS_PER_MINUTE,
    SESSION_TOKEN_BYTES,
)
from mailer.application.auth_types import (
    AuthConfig as AuthConfig,
)
from mailer.application.auth_types import (
    AuthDeps as AuthDeps,
)
from mailer.application.auth_types import (
    AuthFailure as AuthFailure,
)
from mailer.application.auth_types import (
    AuthFailureKind as AuthFailureKind,
)
from mailer.application.auth_types import (
    SessionGrant as SessionGrant,
)
from mailer.application.auth_types import (
    SessionUser as SessionUser,
)
from mailer.application.sending import send_transactional
from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.ports import UserRepository
from mailer.domain.records import (
    LicenseStatus,
    OtpChallenge,
    SessionRecord,
    User,
    UserRole,
)
from mailer.domain.transactional import (
    TransactionalRequest,
    build_transactional_message,
)
from mailer.domain.user_config import UserConfig
from mailer.domain.values import (
    EmailAddress,
    SessionIdHash,
    UserId,
    email_address,
    masked_email,
)


def seed_client_user(
    users: UserRepository, client_email: EmailAddress, now: datetime
) -> UserId:
    existing = users.get_by_email(client_email)
    if existing is not None:
        return existing.id
    return users.create(client_email, UserRole.CLIENT, None, now)


def seed_developer_user(
    users: UserRepository,
    client_email: EmailAddress,
    password_hash: str,
    now: datetime,
) -> UserId | None:
    if not password_hash:
        return None
    developer = developer_email(client_email)
    if developer is None:
        return None
    existing = users.get_by_email(developer)
    if existing is None:
        return users.create(developer, UserRole.DEVELOPER, password_hash, now)
    if existing.password_hash != password_hash:
        users.set_password_hash(existing.id, password_hash)
    return existing.id


def developer_email(client_email: EmailAddress) -> EmailAddress | None:
    _local, _separator, domain = client_email.value.partition("@")
    result = email_address(f"developer@{domain}")
    return result.value if isinstance(result, Ok) else None


def ensure_client_user(deps: AuthDeps) -> UserId:
    return seed_client_user(deps.users, deps.config.client_email, deps.clock.now())


def ensure_developer_user(deps: AuthDeps, password_hash: str) -> UserId | None:
    return seed_developer_user(
        deps.users, deps.config.client_email, password_hash, deps.clock.now()
    )


def login_available(deps: AuthDeps) -> bool:
    return not license_suspended(deps)


def license_suspended(deps: AuthDeps) -> bool:
    return deps.app_state.get().license_status is LicenseStatus.SUSPENDED


def request_otp(deps: AuthDeps, email_text: str, ip: str) -> Result[None, AuthFailure]:
    now = deps.clock.now()
    config = deps.config
    allowed = deps.rate_limiter.allow(
        f"otp-request:{ip}",
        config.otp_request_ip_limit,
        config.otp_request_window_seconds,
    )
    if not allowed or license_suspended(deps):
        return Ok(None)
    user = client_user_for(deps, email_text)
    if user is None or account_locked(user, now):
        return Ok(None)
    if resend_cooldown_active(deps, user, now):
        return Ok(None)
    code = deps.secrets.numeric_code(config.otp_digits)
    deps.otps.create(
        user.id,
        otp_code_hash(deps, user.id, code),
        now,
        now + timedelta(minutes=config.otp_expiry_minutes),
    )
    send_otp_email(deps, user, code, now)
    return Ok(None)


def verify_otp(
    deps: AuthDeps, email_text: str, code: str, ip: str
) -> Result[SessionGrant, AuthFailure]:
    now = deps.clock.now()
    pending = pending_challenge(deps, email_text, ip, now)
    if isinstance(pending, Err):
        return pending
    user, challenge = pending.value
    candidate = otp_code_hash(deps, user.id, code.strip())
    if not hmac.compare_digest(candidate, challenge.code_hash):
        return record_wrong_code(deps, user, challenge, now)
    return grant_session(deps, user, challenge, now)


def pending_challenge(
    deps: AuthDeps, email_text: str, ip: str, now: datetime
) -> Result[tuple[User, OtpChallenge], AuthFailure]:
    config = deps.config
    allowed = deps.rate_limiter.allow(
        f"otp-verify:{ip}", config.otp_verify_ip_limit, config.otp_verify_window_seconds
    )
    if not allowed:
        retry = config.otp_verify_window_seconds // SECONDS_PER_MINUTE
        return Err(AuthFailure(AuthFailureKind.LOCKED, retry_minutes=retry))
    if license_suspended(deps):
        return Err(AuthFailure(AuthFailureKind.SUSPENDED))
    user = client_user_for(deps, email_text)
    if user is None:
        return Err(AuthFailure(AuthFailureKind.NO_CHALLENGE))
    if account_locked(user, now):
        return Err(locked_failure(user, now))
    return live_challenge(deps, user, now)


def live_challenge(
    deps: AuthDeps, user: User, now: datetime
) -> Result[tuple[User, OtpChallenge], AuthFailure]:
    challenge = deps.otps.latest_for_user(user.id)
    if challenge is None or challenge.consumed_at is not None:
        return Err(AuthFailure(AuthFailureKind.NO_CHALLENGE))
    if now >= challenge.expires_at:
        deps.otps.consume(challenge.id, now)
        return Err(AuthFailure(AuthFailureKind.EXPIRED))
    return Ok((user, challenge))


def validate_session(
    deps: AuthDeps, raw_session_id: str
) -> Result[SessionUser, AuthFailure]:
    if not raw_session_id:
        return Err(AuthFailure(AuthFailureKind.INVALID_SESSION))
    record = deps.sessions.get(session_id_hash(raw_session_id))
    if record is None:
        return Err(AuthFailure(AuthFailureKind.INVALID_SESSION))
    now = deps.clock.now()
    failure = session_failure(deps, record, now)
    if failure is not None:
        deps.sessions.delete(record.id_hash)
        return Err(failure)
    user = deps.users.get_by_id(record.user_id)
    if user is None:
        deps.sessions.delete(record.id_hash)
        return Err(AuthFailure(AuthFailureKind.INVALID_SESSION))
    deps.sessions.touch(record.id_hash, now)
    return Ok(SessionUser(user.id, user.email, user.role))


def logout(deps: AuthDeps, raw_session_id: str) -> None:
    if not raw_session_id:
        return
    record = deps.sessions.get(session_id_hash(raw_session_id))
    if record is None:
        return
    deps.sessions.delete(record.id_hash)
    user = deps.users.get_by_id(record.user_id)
    detail = {"email": masked_email(user.email)} if user is not None else {}
    deps.audit.append(deps.clock.now(), "client", "logout", detail)


def make_csrf_token(deps: AuthDeps, cookie_value: str) -> str:
    key = derive_key(deps.config.app_secret, b"csrf")
    return hmac.new(key, cookie_value.encode(), hashlib.sha256).hexdigest()


def verify_csrf(deps: AuthDeps, cookie_value: str, token: str) -> bool:
    if not cookie_value or not token:
        return False
    return hmac.compare_digest(make_csrf_token(deps, cookie_value), token)


def new_csrf_cookie_value(deps: AuthDeps) -> str:
    return encode_token(deps.secrets.token_bytes(CSRF_TOKEN_BYTES))


def otp_code_hash(deps: AuthDeps, user_id: UserId, code: str) -> str:
    key = derive_key(deps.config.app_secret, b"otp-code")
    message = f"{int(user_id)}:{code}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def session_id_hash(raw_session_id: str) -> SessionIdHash:
    return SessionIdHash(hashlib.sha256(raw_session_id.encode()).hexdigest())


def derive_key(app_secret: bytes, purpose: bytes) -> bytes:
    return hashlib.sha256(b"claims-mailer:" + purpose + b":" + app_secret).digest()


def encode_token(raw_bytes: bytes) -> str:
    return base64.urlsafe_b64encode(raw_bytes).decode().rstrip("=")


def client_user_for(deps: AuthDeps, email_text: str) -> User | None:
    parsed = email_address(email_text)
    if isinstance(parsed, Err):
        return None
    user = deps.users.get_by_email(parsed.value)
    if user is None or user.role is not UserRole.CLIENT:
        return None
    return user


def account_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


def locked_failure(user: User, now: datetime) -> AuthFailure:
    locked_until = user.locked_until if user.locked_until is not None else now
    seconds = int((locked_until - now).total_seconds())
    retry = max(1, (seconds + SECONDS_PER_MINUTE - 1) // SECONDS_PER_MINUTE)
    return AuthFailure(AuthFailureKind.LOCKED, retry_minutes=retry)


def resend_cooldown_active(deps: AuthDeps, user: User, now: datetime) -> bool:
    latest = deps.otps.latest_for_user(user.id)
    if latest is None:
        return False
    cooldown = timedelta(seconds=deps.config.resend_cooldown_seconds)
    return now - latest.created_at < cooldown


def send_otp_email(deps: AuthDeps, user: User, code: str, now: datetime) -> None:
    user_config = deps.user_config.current()
    if user_config is None:
        deps.audit.append(
            now,
            "client",
            "otp_send_failed",
            {"email": masked_email(user.email), "code": "not_configured"},
        )
        return
    request = TransactionalRequest(
        user.email,
        user_config.from_address,
        user_config.reply_to_address,
        OTP_SUBJECT,
        otp_body(deps, code, user_config),
        from_name=user_config.from_name,
    )
    message_result = build_transactional_message(request)
    if isinstance(message_result, Err):
        raise ProgrammerError("The sign-in code email could not be built.")
    result = send_transactional(deps.sending, message_result.value)
    if isinstance(result, Err):
        deps.audit.append(
            now,
            "client",
            "otp_send_failed",
            {"email": masked_email(user.email), "code": result.error.code},
        )


def otp_body(deps: AuthDeps, code: str, user_config: UserConfig) -> str:
    config = deps.config
    return (
        f"Your sign-in code is {code}.\n\n"
        f"It expires in {config.otp_expiry_minutes} minutes. "
        "If you did not ask for this code, you can ignore this email.\n\n"
        f"{user_config.business_name}\n"
    )


def record_wrong_code(
    deps: AuthDeps, user: User, challenge: OtpChallenge, now: datetime
) -> Result[SessionGrant, AuthFailure]:
    attempts = challenge.attempts + 1
    max_attempts = deps.config.otp_max_attempts
    locked = attempts >= max_attempts
    with deps.transactions.transaction():
        deps.otps.record_attempt(challenge.id, attempts, now)
        if locked:
            deps.users.set_locked_until(
                user.id, now + timedelta(minutes=deps.config.otp_lockout_minutes)
            )
            deps.otps.consume(challenge.id, now)
            deps.audit.append(
                now, "client", "otp_locked", {"email": masked_email(user.email)}
            )
    if locked:
        retry = deps.config.otp_lockout_minutes
        return Err(AuthFailure(AuthFailureKind.LOCKED, retry_minutes=retry))
    return Err(
        AuthFailure(AuthFailureKind.INVALID_CODE, attempts_left=max_attempts - attempts)
    )


def grant_session(
    deps: AuthDeps, user: User, challenge: OtpChallenge, now: datetime
) -> Result[SessionGrant, AuthFailure]:
    with deps.transactions.transaction():
        deps.otps.consume(challenge.id, now)
    return Ok(create_session(deps, user, now, "login"))


def grant_account_session(deps: AuthDeps, email: EmailAddress) -> SessionGrant:
    now = deps.clock.now()
    user_id = seed_client_user(deps.users, email, now)
    user = deps.users.get_by_id(user_id)
    if user is None:
        raise ProgrammerError("Account user vanished after seeding.")
    return create_session(deps, user, now, "account_login")


def create_session(
    deps: AuthDeps, user: User, now: datetime, action: str
) -> SessionGrant:
    raw_session_id = encode_token(deps.secrets.token_bytes(SESSION_TOKEN_BYTES))
    expires_at = now + timedelta(hours=deps.config.session_absolute_hours)
    record = SessionRecord(
        session_id_hash(raw_session_id), user.id, now, now, expires_at
    )
    with deps.transactions.transaction():
        deps.users.set_locked_until(user.id, None)
        deps.sessions.create(record)
        deps.audit.append(now, "client", action, {"email": masked_email(user.email)})
    return SessionGrant(
        raw_session_id,
        SessionUser(user.id, user.email, user.role),
        make_csrf_token(deps, raw_session_id),
        expires_at,
    )


def session_failure(
    deps: AuthDeps, record: SessionRecord, now: datetime
) -> AuthFailure | None:
    if now >= record.expires_at:
        return AuthFailure(AuthFailureKind.SESSION_EXPIRED)
    idle_deadline = record.last_seen_at + timedelta(
        minutes=deps.config.session_idle_minutes
    )
    if idle_deadline < now:
        return AuthFailure(AuthFailureKind.SESSION_EXPIRED)
    if license_suspended(deps):
        return AuthFailure(AuthFailureKind.SUSPENDED)
    return None
