from datetime import UTC, datetime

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
    ProviderEventRepository,
    RecipientRepository,
    Rng,
    SecretSource,
    SuppressionRepository,
    TemplateRepository,
    Transactions,
)
from mailer.domain.values import CampaignId, ProviderMessageId, SnsMessageId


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
    with transactions.transaction():
        pass
