from datetime import UTC, datetime, timedelta

from tests.fakes.auth import FakeSessionRepository, FakeUserRepository
from tests.fakes.auth_env import SequencedSecretSource
from tests.fakes.messages import address
from tests.fakes.repositories import (
    FakeAppStateRepository,
    FakeAuditRepository,
    FakeCampaignRepository,
    FakeSuppressionRepository,
    FakeTransactions,
)
from tests.fakes.system import FakeClock, FakePasswordHasher

from mailer.application.admin import (
    AdminConfig,
    AdminDeps,
    AdminFailureKind,
    admin_dashboard,
    admin_login,
    admin_logout,
    restore,
    suspend,
    validate_admin_session,
)
from mailer.application.auth import session_id_hash
from mailer.domain.errors import Err, Ok
from mailer.domain.records import (
    LicenseStatus,
    SessionRecord,
    SuppressionReason,
    UserRole,
)
from mailer.domain.values import EmailAddress
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter

NOW = datetime(2026, 3, 2, 8, tzinfo=UTC)
CLIENT_EMAIL = "client@example.com"
DEVELOPER_EMAIL = "developer@example.com"
PASSWORD = "correct horse battery staple"
IP = "203.0.113.7"
LOCKOUT_MINUTES = 15
MAX_FAILURES = 5


class AdminEnv:
    def __init__(self, config: AdminConfig | None = None) -> None:
        self.users = FakeUserRepository()
        self.sessions = FakeSessionRepository()
        self.app_state = FakeAppStateRepository()
        self.audit = FakeAuditRepository()
        self.campaigns = FakeCampaignRepository()
        self.suppressions = FakeSuppressionRepository()
        self.clock = FakeClock(NOW)
        self.hasher = FakePasswordHasher()
        self.deps = AdminDeps(
            users=self.users,
            sessions=self.sessions,
            app_state=self.app_state,
            audit=self.audit,
            transactions=FakeTransactions(),
            clock=self.clock,
            secrets=SequencedSecretSource(),
            hasher=self.hasher,
            limiter=SingleProcessRateLimiter(self.clock),
            config=config if config is not None else admin_config(),
            campaigns=self.campaigns,
            suppressions=self.suppressions,
        )
        self.client_id = self.users.create(
            address(CLIENT_EMAIL), UserRole.CLIENT, None, NOW
        )

    def add_developer(self, password_hash: str | None = "default") -> None:
        stored = (
            self.hasher.hash(PASSWORD) if password_hash == "default" else password_hash
        )
        self.users.create(address(DEVELOPER_EMAIL), UserRole.DEVELOPER, stored, NOW)

    def client_session(self) -> str:
        raw = "client-session-token"
        self.sessions.create(
            SessionRecord(
                session_id_hash(raw),
                self.client_id,
                NOW,
                NOW,
                NOW + timedelta(hours=8),
            )
        )
        return raw


def admin_config(ip_limit: int = 20) -> AdminConfig:
    return AdminConfig(
        client_email=address(CLIENT_EMAIL),
        app_secret=b"test-app-secret",
        session_idle_minutes=60,
        session_absolute_hours=8,
        max_failures=MAX_FAILURES,
        lockout_minutes=LOCKOUT_MINUTES,
        ip_limit=ip_limit,
        ip_window_seconds=900,
    )


def test_admin_login_success_creates_a_valid_session() -> None:
    env = AdminEnv()
    env.add_developer()

    result = admin_login(env.deps, PASSWORD, IP)

    assert isinstance(result, Ok)
    assert result.value.user.role is UserRole.DEVELOPER
    assert result.value.user.email == EmailAddress(DEVELOPER_EMAIL)
    assert result.value.csrf_token
    validated = validate_admin_session(env.deps, result.value.raw_session_id)
    assert isinstance(validated, Ok)
    actions = [entry.action for entry in env.audit.entries]
    assert "admin_login" in actions


def test_admin_login_wrong_password_is_generic_invalid() -> None:
    env = AdminEnv()
    env.add_developer()

    result = admin_login(env.deps, "wrong", IP)

    assert isinstance(result, Err)
    assert result.error.kind is AdminFailureKind.INVALID
    assert env.sessions.sessions == {}


def test_admin_login_disabled_without_a_developer_user() -> None:
    env = AdminEnv()

    result = admin_login(env.deps, PASSWORD, IP)

    assert isinstance(result, Err)
    assert result.error.kind is AdminFailureKind.INVALID


def test_admin_login_disabled_without_a_password_hash() -> None:
    env = AdminEnv()
    env.add_developer(password_hash=None)

    result = admin_login(env.deps, PASSWORD, IP)

    assert isinstance(result, Err)
    assert result.error.kind is AdminFailureKind.INVALID


def test_admin_login_locks_out_after_five_failures() -> None:
    env = AdminEnv()
    env.add_developer()

    results = [admin_login(env.deps, "wrong", IP) for _ in range(MAX_FAILURES)]

    for result in results[:-1]:
        assert isinstance(result, Err)
        assert result.error.kind is AdminFailureKind.INVALID
    last = results[-1]
    assert isinstance(last, Err)
    assert last.error.kind is AdminFailureKind.LOCKED
    assert last.error.retry_minutes == LOCKOUT_MINUTES
    correct = admin_login(env.deps, PASSWORD, IP)
    assert isinstance(correct, Err)
    assert correct.error.kind is AdminFailureKind.LOCKED


def test_admin_login_works_again_after_the_lockout() -> None:
    env = AdminEnv()
    env.add_developer()
    for _ in range(MAX_FAILURES):
        admin_login(env.deps, "wrong", IP)
    env.clock.value += timedelta(minutes=LOCKOUT_MINUTES + 1)

    result = admin_login(env.deps, PASSWORD, IP)

    assert isinstance(result, Ok)


def test_admin_login_success_resets_the_failure_count() -> None:
    env = AdminEnv()
    env.add_developer()
    for _ in range(MAX_FAILURES - 1):
        admin_login(env.deps, "wrong", IP)
    assert isinstance(admin_login(env.deps, PASSWORD, IP), Ok)

    result = admin_login(env.deps, "wrong", IP)

    assert isinstance(result, Err)
    assert result.error.kind is AdminFailureKind.INVALID


def test_admin_login_ip_limit_blocks_further_attempts() -> None:
    env = AdminEnv(config=admin_config(ip_limit=3))
    env.add_developer()

    for _ in range(3):
        admin_login(env.deps, "wrong", IP)
    blocked = admin_login(env.deps, PASSWORD, IP)

    assert isinstance(blocked, Err)
    assert blocked.error.kind is AdminFailureKind.LOCKED


def test_validate_admin_session_rejects_a_client_session() -> None:
    env = AdminEnv()
    env.add_developer()
    raw = env.client_session()

    result = validate_admin_session(env.deps, raw)

    assert isinstance(result, Err)
    assert result.error.kind is AdminFailureKind.INVALID_SESSION
    assert env.sessions.get(session_id_hash(raw)) is not None


def test_validate_admin_session_expires_and_deletes() -> None:
    env = AdminEnv()
    env.add_developer()
    result = admin_login(env.deps, PASSWORD, IP)
    assert isinstance(result, Ok)
    env.clock.value += timedelta(hours=9)

    validated = validate_admin_session(env.deps, result.value.raw_session_id)

    assert isinstance(validated, Err)
    assert validated.error.kind is AdminFailureKind.SESSION_EXPIRED
    assert env.sessions.get(session_id_hash(result.value.raw_session_id)) is None


def test_admin_session_survives_suspension() -> None:
    env = AdminEnv()
    env.add_developer()
    result = admin_login(env.deps, PASSWORD, IP)
    assert isinstance(result, Ok)

    suspend(env.deps, "unpaid")
    validated = validate_admin_session(env.deps, result.value.raw_session_id)

    assert isinstance(validated, Ok)


def test_suspend_deletes_client_sessions_and_blocks_the_license() -> None:
    env = AdminEnv()
    env.add_developer()
    raw = env.client_session()

    suspend(env.deps, "unpaid invoice")

    state = env.app_state.get()
    assert state.license_status is LicenseStatus.SUSPENDED
    assert state.license_reason == "unpaid invoice"
    assert env.sessions.get(session_id_hash(raw)) is None
    actions = [entry.action for entry in env.audit.entries]
    assert "license_suspended" in actions


def test_restore_reactivates_the_license() -> None:
    env = AdminEnv()
    env.add_developer()
    suspend(env.deps, "unpaid")

    restore(env.deps)

    state = env.app_state.get()
    assert state.license_status is LicenseStatus.ACTIVE
    assert state.license_reason is None
    actions = [entry.action for entry in env.audit.entries]
    assert "license_restored" in actions


def test_admin_logout_deletes_the_session() -> None:
    env = AdminEnv()
    env.add_developer()
    result = admin_login(env.deps, PASSWORD, IP)
    assert isinstance(result, Ok)

    admin_logout(env.deps, result.value.raw_session_id)

    validated = validate_admin_session(env.deps, result.value.raw_session_id)
    assert isinstance(validated, Err)
    actions = [entry.action for entry in env.audit.entries]
    assert "admin_logout" in actions


def test_admin_dashboard_reports_license_audit_and_counts() -> None:
    env = AdminEnv()
    env.add_developer()
    admin_login(env.deps, PASSWORD, IP)
    env.suppressions.add(
        address("gone@example.com"), SuppressionReason.MANUAL, NOW, None
    )

    data = admin_dashboard(env.deps)

    assert data.license_status is LicenseStatus.ACTIVE
    assert data.suppression_count == 1
    assert data.campaigns == ()
    assert [entry.action for entry in data.audit] == ["admin_login"]
