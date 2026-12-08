from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from mailer.application.sending import SendingDeps
from mailer.domain.ports import (
    AppStateRepository,
    AuditRepository,
    Clock,
    OtpChallengeRepository,
    RateLimiter,
    SecretSource,
    SessionRepository,
    Transactions,
    UserRepository,
)
from mailer.domain.records import UserRole
from mailer.domain.values import EmailAddress, UserId

SESSION_TOKEN_BYTES = 32
CSRF_TOKEN_BYTES = 32
SECONDS_PER_MINUTE = 60
OTP_SUBJECT = "Your sign-in code"


@dataclass(frozen=True)
class AuthConfig:
    client_email: EmailAddress
    sender_address: EmailAddress
    reply_to_address: EmailAddress
    company_name: str
    app_secret: bytes = field(repr=False)
    otp_digits: int = 6
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 5
    otp_lockout_minutes: int = 15
    session_idle_minutes: int = 60
    session_absolute_hours: int = 8
    resend_cooldown_seconds: int = 30
    otp_request_ip_limit: int = 5
    otp_request_window_seconds: int = 900
    otp_verify_ip_limit: int = 20
    otp_verify_window_seconds: int = 900


@dataclass(frozen=True)
class AuthDeps:
    users: UserRepository
    otps: OtpChallengeRepository
    sessions: SessionRepository
    app_state: AppStateRepository
    audit: AuditRepository
    transactions: Transactions
    sending: SendingDeps
    clock: Clock
    secrets: SecretSource
    rate_limiter: RateLimiter
    config: AuthConfig


class AuthFailureKind(Enum):
    INVALID_CODE = "invalid_code"
    EXPIRED = "expired"
    LOCKED = "locked"
    SUSPENDED = "suspended"
    NO_CHALLENGE = "no_challenge"
    INVALID_SESSION = "invalid_session"
    SESSION_EXPIRED = "session_expired"


@dataclass(frozen=True)
class AuthFailure:
    kind: AuthFailureKind
    attempts_left: int | None = None
    retry_minutes: int | None = None


@dataclass(frozen=True)
class SessionUser:
    user_id: UserId
    email: EmailAddress
    role: UserRole


@dataclass(frozen=True)
class SessionGrant:
    raw_session_id: str
    user: SessionUser
    csrf_token: str
    expires_at: datetime
