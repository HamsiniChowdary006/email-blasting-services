from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Sequence

from mailer.application.campaigns_types import CampaignDeps
from mailer.application.sending_types import (
    SendingDeps,
    SendingMessageConfig,
    SendingPacingConfig,
    SendingRuntime,
    SendingStores,
)
from mailer.domain.import_types import ImportLimits, RawRow, RawTable
from mailer.domain.ports import RecipientFileReaders
from mailer.domain.records import LicenseStatus
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.screening import ScreeningIdentity
from mailer.domain.values import EmailAddress
from mailer.infra.files.csv_export import CsvExporter
from mailer.infra.mail.fake_gateway import FakeMailGateway
from tests.fakes.files import FakeRecipientFileReader
from tests.fakes.messages import sender_identity
from tests.fakes.repositories import (
    FakeAppStateRepository,
    FakeAuditRepository,
    FakeCampaignRepository,
    FakeImportSkipRepository,
    FakeRecipientRepository,
    FakeSuppressionRepository,
    FakeTemplateRepository,
    FakeTransactions,
)
from tests.fakes.rng import SeededRng
from tests.fakes.sending import UNSUBSCRIBE_SECRET, scheduler_config
from tests.fakes.system import FakeClock, FakeLicenseProvider

START = datetime(2026, 3, 2, 8, tzinfo=UTC)
HEADERS = ("email", "first_name", "last_name", "company", "list_type")
PUBLIC_BASE_URL = "https://mailer.example.com"


def make_table(rows: Sequence[tuple[str, ...]]) -> RawTable:
    return RawTable(
        HEADERS, tuple(RawRow(index + 2, row) for index, row in enumerate(rows))
    )


def default_rows() -> tuple[tuple[str, ...], ...]:
    return (
        ("jane@example.com", "Jane", "Doe", "Acme", "cold"),
        ("bob@example.com", "Bob", "Smith", "Globex", "opt_in"),
        ("carol@example.com", "Carol", "Jones", "Initech", ""),
    )


@dataclass
class CampaignEnv:
    deps: CampaignDeps
    campaigns: FakeCampaignRepository
    recipients: FakeRecipientRepository
    suppressions: FakeSuppressionRepository
    template: FakeTemplateRepository
    app_state: FakeAppStateRepository
    audit: FakeAuditRepository
    skips: FakeImportSkipRepository
    clock: FakeClock
    gateway: FakeMailGateway
    sending: SendingDeps


@dataclass(frozen=True)
class CampaignEnvOptions:
    rows: tuple[tuple[str, ...], ...] | None = None
    headers: tuple[str, ...] = HEADERS
    limits: ImportLimits | None = None
    config: SchedulerConfig | None = None
    start: datetime = START
    screening_identity: ScreeningIdentity | None = None


def make_campaign_env(options: CampaignEnvOptions | None = None) -> CampaignEnv:
    chosen = options if options is not None else CampaignEnvOptions()
    rows = chosen.rows if chosen.rows is not None else default_rows()
    table = RawTable(
        chosen.headers,
        tuple(RawRow(index + 2, row) for index, row in enumerate(rows)),
    )
    campaigns = FakeCampaignRepository()
    suppressions = FakeSuppressionRepository()
    recipients = FakeRecipientRepository(campaigns, suppressions)
    template = FakeTemplateRepository()
    app_state = FakeAppStateRepository()
    audit = FakeAuditRepository()
    skips = FakeImportSkipRepository()
    transactions = FakeTransactions()
    clock = FakeClock(chosen.start)
    gateway = FakeMailGateway()
    rng = SeededRng(11)
    config = chosen.config if chosen.config is not None else scheduler_config()
    sending = SendingDeps(
        stores=SendingStores(transactions, campaigns, recipients, suppressions, audit),
        runtime=SendingRuntime(
            app_state,
            FakeLicenseProvider(LicenseStatus.ACTIVE),
            gateway,
            clock,
            rng,
        ),
        message=SendingMessageConfig(
            sender_identity(), UNSUBSCRIBE_SECRET, PUBLIC_BASE_URL
        ),
        pacing=SendingPacingConfig(config, 3, (2, 10, 30), 30, 5),
    )
    reader = FakeRecipientFileReader(table)
    deps = CampaignDeps(
        campaigns=campaigns,
        recipients=recipients,
        suppressions=suppressions,
        template=template,
        app_state=app_state,
        audit=audit,
        skips=skips,
        transactions=transactions,
        clock=clock,
        rng=rng,
        scheduler_config=config,
        sender=sender_identity(),
        screening_identity=(
            chosen.screening_identity
            if chosen.screening_identity is not None
            else ScreeningIdentity(
                "Claims Co",
                EmailAddress("sender@send.example.com"),
                "example.com",
            )
        ),
        unsubscribe_secret=UNSUBSCRIBE_SECRET,
        public_base_url=PUBLIC_BASE_URL,
        sending_deps=sending,
        exporter=CsvExporter(),
        limits=chosen.limits if chosen.limits is not None else ImportLimits(),
        readers=RecipientFileReaders(reader, reader),
    )
    return CampaignEnv(
        deps,
        campaigns,
        recipients,
        suppressions,
        template,
        app_state,
        audit,
        skips,
        clock,
        gateway,
        sending,
    )
