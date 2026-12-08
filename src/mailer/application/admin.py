import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

from mailer.application.auth import (
    SessionUser,
    derive_key,
    developer_email,
    encode_token,
    session_id_hash,
)
from mailer.application.auth_types import SESSION_TOKEN_BYTES
from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import (
    AppStateRepository,
    AuditRepository,
    CampaignRepository,
    Clock,
    PasswordHasher,
    RateLimiter,
    SecretSource,
    SessionRepository,
    SuppressionRepository,
    Transactions,
    UserRepository,
)
from mailer.domain.records import (
    AuditEntry,
    Campaign,
    LicenseStatus,
    SessionRecord,
    User,
    UserRole,
)
from mailer.domain.values import EmailAddress, masked_email

SECONDS_PER_MINUTE = 60
AUDIT_SCAN_LIMIT = 50
RECENT_CAMPAIGN_LIMIT = 10


@dataclass(frozen=True)
class AdminConfig:
    client_email: EmailAddress
    app_secret: bytes = field(repr=False)
    session_idle_minutes: int = 60
    session_absolute_hours: int = 8
    max_failures: int = 5
    lockout_minutes: int = 15
    ip_limit: int = 20
    ip_window_seconds: int = 900


@dataclass(frozen=True)
class AdminDeps:
    users: UserRepository
    sessions: SessionRepository
    app_state: AppStateRepository
    audit: AuditRepository
    transactions: Transactions
    clock: Clock
    secrets: SecretSource
    hasher: PasswordHasher
    limiter: RateLimiter
    config: AdminConfig
    campaigns: CampaignRepository
    suppressions: SuppressionRepository


class AdminFailureKind(Enum):
    INVALID = "invalid"
    LOCKED = "locked"
    INVALID_SESSION = "invalid_session"
    SESSION_EXPIRED = "session_expired"


@dataclass(frozen=True)
class AdminFailure:
    kind: AdminFailureKind
    retry_minutes: int | None = None


@dataclass(frozen=True)
class AdminGrant:
    raw_session_id: str
    user: SessionUser
    csrf_token: str
    expires_at: datetime


@dataclass(frozen=True)
class AdminDashboard:
    license_status: LicenseStatus
    license_reason: str | None
    license_changed_at: datetime | None
    audit: tuple[AuditEntry, ...]
    suppression_count: int
    campaigns: tuple[Campaign, ...]


def admin_login(
    deps: AdminDeps, password: str, ip: str
) -> Result[AdminGrant, AdminFailure]:
    now = deps.clock.now()
    config = deps.config
    allowed = deps.limiter.allow(
        f"admin-login:{ip}", config.ip_limit, config.ip_window_seconds
    )
    if not allowed:
        retry = config.ip_window_seconds // SECONDS_PER_MINUTE
        return Err(AdminFailure(AdminFailureKind.LOCKED, retry_minutes=retry))
    user = developer_user(deps)
    if user is None or not user.password_hash:
        deps.audit.append(
            now, "developer", "admin_login_failed", {"reason": "disabled"}
        )
        return Err(AdminFailure(AdminFailureKind.INVALID))
    if account_locked(user, now):
        return Err(locked_failure(user, now))
    if not deps.hasher.verify(password, user.password_hash):
        return record_failed_login(deps, user, now)
    return grant_admin_session(deps, user, now)


def developer_user(deps: AdminDeps) -> User | None:
    email = developer_email(deps.config.client_email)
    if email is None:
        return None
    user = deps.users.get_by_email(email)
    if user is None or user.role is not UserRole.DEVELOPER:
        return None
    return user


def account_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


def locked_failure(user: User, now: datetime) -> AdminFailure:
    locked_until = user.locked_until if user.locked_until is not None else now
    seconds = int((locked_until - now).total_seconds())
    retry = max(1, (seconds + SECONDS_PER_MINUTE - 1) // SECONDS_PER_MINUTE)
    return AdminFailure(AdminFailureKind.LOCKED, retry_minutes=retry)


def record_failed_login(
    deps: AdminDeps, user: User, now: datetime
) -> Result[AdminGrant, AdminFailure]:
    with deps.transactions.transaction():
        deps.audit.append(
            now,
            "developer",
            "admin_login_failed",
            {"email": masked_email(user.email)},
        )
        failures = consecutive_failures(deps)
        if failures >= deps.config.max_failures:
            deps.users.set_locked_until(
                user.id, now + timedelta(minutes=deps.config.lockout_minutes)
            )
            deps.audit.append(
                now,
                "developer",
                "admin_locked",
                {"email": masked_email(user.email)},
            )
            retry = deps.config.lockout_minutes
            return Err(AdminFailure(AdminFailureKind.LOCKED, retry_minutes=retry))
    return Err(AdminFailure(AdminFailureKind.INVALID))


def consecutive_failures(deps: AdminDeps) -> int:
    failures = 0
    for entry in deps.audit.recent(AUDIT_SCAN_LIMIT):
        if entry.action == "admin_login_failed":
            failures += 1
            continue
        if entry.action in ("admin_login", "admin_locked"):
            break
    return failures


def grant_admin_session(
    deps: AdminDeps, user: User, now: datetime
) -> Result[AdminGrant, AdminFailure]:
    raw_session_id = encode_token(deps.secrets.token_bytes(SESSION_TOKEN_BYTES))
    expires_at = now + timedelta(hours=deps.config.session_absolute_hours)
    record = SessionRecord(
        session_id_hash(raw_session_id), user.id, now, now, expires_at
    )
    with deps.transactions.transaction():
        deps.users.set_locked_until(user.id, None)
        deps.sessions.create(record)
        deps.audit.append(
            now, "developer", "admin_login", {"email": masked_email(user.email)}
        )
    grant = AdminGrant(
        raw_session_id,
        SessionUser(user.id, user.email, user.role),
        admin_csrf_token(deps, raw_session_id),
        expires_at,
    )
    return Ok(grant)


def admin_csrf_token(deps: AdminDeps, cookie_value: str) -> str:
    key = derive_key(deps.config.app_secret, b"csrf")
    return hmac.new(key, cookie_value.encode(), hashlib.sha256).hexdigest()


def validate_admin_session(
    deps: AdminDeps, raw_session_id: str
) -> Result[SessionUser, AdminFailure]:
    if not raw_session_id:
        return Err(AdminFailure(AdminFailureKind.INVALID_SESSION))
    record = deps.sessions.get(session_id_hash(raw_session_id))
    if record is None:
        return Err(AdminFailure(AdminFailureKind.INVALID_SESSION))
    now = deps.clock.now()
    if session_expired(deps, record, now):
        deps.sessions.delete(record.id_hash)
        return Err(AdminFailure(AdminFailureKind.SESSION_EXPIRED))
    user = deps.users.get_by_id(record.user_id)
    if user is None:
        deps.sessions.delete(record.id_hash)
        return Err(AdminFailure(AdminFailureKind.INVALID_SESSION))
    if user.role is not UserRole.DEVELOPER:
        return Err(AdminFailure(AdminFailureKind.INVALID_SESSION))
    deps.sessions.touch(record.id_hash, now)
    return Ok(SessionUser(user.id, user.email, user.role))


def session_expired(deps: AdminDeps, record: SessionRecord, now: datetime) -> bool:
    if now >= record.expires_at:
        return True
    idle_deadline = record.last_seen_at + timedelta(
        minutes=deps.config.session_idle_minutes
    )
    return idle_deadline < now


def admin_logout(deps: AdminDeps, raw_session_id: str) -> None:
    if not raw_session_id:
        return
    record = deps.sessions.get(session_id_hash(raw_session_id))
    if record is None:
        return
    deps.sessions.delete(record.id_hash)
    user = deps.users.get_by_id(record.user_id)
    detail = {"email": masked_email(user.email)} if user is not None else {}
    deps.audit.append(deps.clock.now(), "developer", "admin_logout", detail)


def suspend(deps: AdminDeps, reason: str) -> None:
    now = deps.clock.now()
    cleaned = reason.strip()
    with deps.transactions.transaction():
        deps.app_state.set_license(
            LicenseStatus.SUSPENDED, cleaned if cleaned else None, now
        )
        client = deps.users.get_by_email(deps.config.client_email)
        if client is not None:
            deps.sessions.delete_for_user(client.id)
        deps.audit.append(now, "developer", "license_suspended", {"reason": cleaned})


def restore(deps: AdminDeps) -> None:
    now = deps.clock.now()
    with deps.transactions.transaction():
        deps.app_state.set_license(LicenseStatus.ACTIVE, None, now)
        deps.audit.append(now, "developer", "license_restored", {})


def admin_dashboard(deps: AdminDeps) -> AdminDashboard:
    state = deps.app_state.get()
    return AdminDashboard(
        license_status=state.license_status,
        license_reason=state.license_reason,
        license_changed_at=state.license_changed_at,
        audit=deps.audit.recent(AUDIT_SCAN_LIMIT),
        suppression_count=deps.suppressions.count(),
        campaigns=deps.campaigns.list_recent(RECENT_CAMPAIGN_LIMIT),
    )
