from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Sequence
from zoneinfo import ZoneInfo

from mailer.application.sending import (
    SendingDeps,
    SendingMessageConfig,
    SendingPacingConfig,
    SendingRuntime,
    SendingStores,
)
from mailer.domain.errors import Ok
from mailer.domain.ports import Rng
from mailer.domain.records import (
    CampaignStatus,
    ListType,
    NewCampaign,
    NewRecipient,
    Recipient,
)
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.values import CampaignId
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.system.license import DbLicenseProvider
from tests.fakes.messages import address
from tests.fakes.rng import SeededRng
from tests.fakes.system import FakeClock
from tests.fakes.user_config import FakeUserConfigProvider

START = datetime(2026, 3, 2, 8, tzinfo=ZoneInfo("UTC"))
UNSUBSCRIBE_SECRET = b"sending-test-secret"
PUBLIC_BASE_URL = "https://mailer.example.com"


@dataclass
class SendingEnv:
    database: Database
    campaigns: SqliteCampaignRepository
    recipients: SqliteRecipientRepository
    suppressions: SqliteSuppressionRepository
    app_state: SqliteAppStateRepository
    audit: SqliteAuditRepository
    gateway: FakeMailGateway
    clock: FakeClock
    deps: SendingDeps
    user_config: FakeUserConfigProvider


def scheduler_config(
    daily_cap: int = 50,
    max_per_hour: int = 75,
    ramp_enabled: bool = False,
    ramp_caps: tuple[int, ...] = (50,),
    min_gap_seconds: int = 20,
) -> SchedulerConfig:
    return SchedulerConfig(
        timezone=ZoneInfo("UTC"),
        window_start=time(8),
        window_end=time(18),
        sending_days=(0, 1, 2, 3, 4, 5, 6),
        daily_cap=daily_cap,
        min_batch=2,
        max_batch=5,
        min_gap_seconds=min_gap_seconds,
        max_per_hour=max_per_hour,
        ramp_caps=ramp_caps,
        ramp_enabled=ramp_enabled,
    )


@dataclass(frozen=True)
class SendingEnvOptions:
    config: SchedulerConfig | None = None
    rng: Rng | None = None
    tick_limit: int = 5
    retry_attempts: int = 3
    retry_backoff_minutes: tuple[int, ...] = (2, 10, 30)
    lateness_grace_minutes: int = 30
    start: datetime = START


def make_sending_env(
    tmp_path: Path, options: SendingEnvOptions | None = None
) -> SendingEnv:
    chosen = options if options is not None else SendingEnvOptions()
    database = Database(tmp_path / "mailer.db")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC")),
    )
    campaigns = SqliteCampaignRepository(database)
    recipients = SqliteRecipientRepository(database)
    suppressions = SqliteSuppressionRepository(database)
    app_state = SqliteAppStateRepository(database)
    audit = SqliteAuditRepository(database)
    gateway = FakeMailGateway()
    clock = FakeClock(chosen.start)
    user_config = FakeUserConfigProvider()
    deps = SendingDeps(
        stores=SendingStores(database, campaigns, recipients, suppressions, audit),
        runtime=SendingRuntime(
            app_state,
            DbLicenseProvider(app_state),
            gateway,
            clock,
            chosen.rng if chosen.rng is not None else SeededRng(11),
        ),
        message=SendingMessageConfig(UNSUBSCRIBE_SECRET, PUBLIC_BASE_URL),
        pacing=SendingPacingConfig(
            chosen.config if chosen.config is not None else scheduler_config(),
            chosen.retry_attempts,
            chosen.retry_backoff_minutes,
            chosen.lateness_grace_minutes,
            chosen.tick_limit,
        ),
        user_config=user_config,
    )
    return SendingEnv(
        database,
        campaigns,
        recipients,
        suppressions,
        app_state,
        audit,
        gateway,
        clock,
        deps,
        user_config,
    )


def add_scheduled_campaign(
    env: SendingEnv,
    emails: Sequence[str],
    send_at: datetime | Sequence[datetime],
    subject: str = "Hello {{first_name}}",
    body: str = "Hi {{first_name}}, your update is ready.",
) -> CampaignId:
    campaign_id = env.campaigns.create(
        NewCampaign("March", "march.csv", subject, body, env.clock.now())
    )
    env.recipients.add_many(
        campaign_id,
        tuple(
            NewRecipient(address(email), ListType.COLD, f"User{index}")
            for index, email in enumerate(emails)
        ),
    )
    rows = env.recipients.list_for_campaign(campaign_id)
    times = (
        tuple(send_at for _ in rows)
        if isinstance(send_at, datetime)
        else tuple(send_at)
    )
    env.recipients.schedule(
        tuple((row.id, at) for row, at in zip(rows, times, strict=False))
    )
    env.campaigns.set_status(campaign_id, CampaignStatus.SCHEDULED)
    return campaign_id


def campaign_recipients(
    env: SendingEnv, campaign_id: CampaignId
) -> tuple[Recipient, ...]:
    return env.recipients.list_for_campaign(campaign_id)


def emails(count: int, prefix: str = "user") -> tuple[str, ...]:
    return tuple(f"{prefix}{index}@example.com" for index in range(count))


def drive_until_sent(env: SendingEnv, campaign_id: CampaignId) -> None:
    from datetime import timedelta

    from mailer.application.sending import tick
    from mailer.domain.states import RecipientStatus

    for _ in range(400):
        rows = campaign_recipients(env, campaign_id)
        if all(row.status is RecipientStatus.SENT for row in rows):
            return
        env.clock.value += timedelta(minutes=5)
        tick(env.deps)
    raise AssertionError("Recipients were not all sent while driving the clock.")


def delivery_subject(message: object) -> object:
    from mailer.domain.rendering import LIST_UNSUBSCRIBE_HEADER, RenderedMessage
    from mailer.domain.tokens import verify_unsubscribe_token

    assert isinstance(message, RenderedMessage)
    headers = dict(message.headers)
    raw = headers[LIST_UNSUBSCRIBE_HEADER]
    token = raw.strip("<>").rsplit("/", maxsplit=1)[-1]
    result = verify_unsubscribe_token(token, UNSUBSCRIBE_SECRET)
    assert isinstance(result, Ok)
    return result.value
