from datetime import UTC, datetime

from tests.fakes.auth import (
    FakeOtpChallengeRepository,
    FakeRateLimiter,
    FakeSessionRepository,
    FakeUserRepository,
)
from tests.fakes.messages import rendered_message
from tests.fakes.repositories import (
    FakeAppStateRepository,
    FakeAuditRepository,
    FakeCampaignRepository,
    FakeProviderEventRepository,
    FakeRecipientRepository,
    FakeSuppressionRepository,
    FakeTemplateRepository,
    FakeTransactions,
)
from tests.fakes.rng import SeededRng
from tests.fakes.system import (
    FakeClock,
    FakeLicenseProvider,
    FakeMailGateway,
    FakeSecretSource,
)

from mailer.domain.errors import Ok
from mailer.domain.ports import (
    AppStateRepository,
    AuditRepository,
    CampaignRepository,
    Clock,
    LicenseProvider,
    LicenseStatus,
    MailGateway,
    OtpChallengeRepository,
    ProviderEventRepository,
    RateLimiter,
    RecipientRepository,
    Rng,
    SecretSource,
    SessionRepository,
    SuppressionRepository,
    TemplateRepository,
    Transactions,
    UserRepository,
)
from mailer.domain.records import UserRole
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    ProviderMessageId,
    SessionIdHash,
    SnsMessageId,
)


def test_fakes_implement_every_domain_protocol() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    clock: Clock = FakeClock(now)
    rng: Rng = SeededRng(1)
    secrets: SecretSource = FakeSecretSource()
    fake_gateway = FakeMailGateway()
    gateway: MailGateway = fake_gateway
    license_provider: LicenseProvider = FakeLicenseProvider(LicenseStatus.ACTIVE)
    transactions: Transactions = FakeTransactions()
    campaigns: CampaignRepository = FakeCampaignRepository()
    recipients: RecipientRepository = FakeRecipientRepository()
    suppressions: SuppressionRepository = FakeSuppressionRepository()
    templates: TemplateRepository = FakeTemplateRepository()
    app_state: AppStateRepository = FakeAppStateRepository()
    audit: AuditRepository = FakeAuditRepository()
    events: ProviderEventRepository = FakeProviderEventRepository()
    users: UserRepository = FakeUserRepository()
    otps: OtpChallengeRepository = FakeOtpChallengeRepository()
    sessions: SessionRepository = FakeSessionRepository()
    limiter: RateLimiter = FakeRateLimiter(now)

    assert clock.now() == now
    assert rng.randint(1, 1) == 1
    assert secrets.numeric_code(2) == "00"
    message = rendered_message()
    assert gateway.send(message) == Ok(ProviderMessageId("fake-000001"))
    assert fake_gateway.messages == [message]
    assert license_provider.status() is LicenseStatus.ACTIVE
    assert campaigns.list_recent(1) == ()
    assert recipients.list_for_campaign(CampaignId(1)) == ()
    assert suppressions.count() == 0
    assert templates.get() is None
    assert app_state.get().paused is False
    assert audit.recent(1) == ()
    assert events.record(SnsMessageId("event"), now, "bounce") is True
    user_id = users.create(
        EmailAddress("client@example.com"), UserRole.CLIENT, None, now
    )
    assert users.get_by_id(user_id) is not None
    assert otps.latest_for_user(user_id) is None
    assert sessions.get(SessionIdHash("missing")) is None
    assert limiter.allow("ip", 1, 60) is True
    with transactions.transaction():
        pass
