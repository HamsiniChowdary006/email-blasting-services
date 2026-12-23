import re
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

import uvicorn

from mailer.application.sending import startup_recovery, tick
from mailer.application.sending_types import TickReport
from mailer.bootstrap import (
    AppRuntime,
    RuntimeAdapters,
    build_app_runtime,
    open_database,
)
from mailer.config import Settings, settings_from_mapping
from mailer.domain.errors import Err
from mailer.domain.records import Campaign, CampaignStatus, Recipient
from mailer.domain.rendering import RenderedMessage
from mailer.domain.states import RecipientStatus
from mailer.domain.transactional import TransactionalMessage
from mailer.domain.values import CampaignId, EmailAddress, email_address
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.system.passwords import Argon2PasswordHasher
from tools.driver.clock import MutableClock
from tools.driver.rng import DriverRng

CLIENT_EMAIL = "client@example.com"
ADMIN_PASSWORD = "correct horse battery staple"
COMPANY_NAME = "Claims Co"
POSTAL_ADDRESS = "100 Example Street, Springfield, IL 62701"
START = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
RNG_SEED = 20261207
STARTUP_POLLS = 500
POLL_SECONDS = 0.01
STOP_TIMEOUT_SECONDS = 10.0
CODE_PATTERN = re.compile(r"\b(\d{6})\b")
UNSUBSCRIBE_PATTERN = re.compile(r"https://127\.0\.0\.1:\d+/unsubscribe/\S+")


@dataclass
class DriverHarness:
    settings: Settings
    database: Database
    runtime: AppRuntime
    clock: MutableClock
    gateway: FakeMailGateway
    server: uvicorn.Server
    thread: Thread
    base_url: str
    public_base_url: str
    campaigns: SqliteCampaignRepository
    recipients: SqliteRecipientRepository
    suppressions: SqliteSuppressionRepository
    audit: SqliteAuditRepository

    def tick(self) -> TickReport:
        return tick(self.runtime.sending_deps)

    def recover(self) -> int:
        return startup_recovery(self.runtime.sending_deps)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(STOP_TIMEOUT_SECONDS)
        self.database.close()

    def address(self, text: str) -> EmailAddress:
        result = email_address(text)
        if isinstance(result, Err):
            raise AssertionError(f"Driver address is invalid: {text}")
        return result.value

    def marketing_deliveries(self) -> tuple[RenderedMessage, ...]:
        return tuple(
            message
            for message in self.gateway.sent_messages
            if isinstance(message, RenderedMessage)
        )

    def deliveries_to(self, email_text: str) -> tuple[RenderedMessage, ...]:
        return tuple(
            message
            for message in self.marketing_deliveries()
            if message.to.value == email_text
        )

    def transactional_count(self) -> int:
        return sum(
            1
            for message in self.gateway.messages
            if isinstance(message, TransactionalMessage)
        )

    def latest_otp_code(self) -> str:
        messages = [
            message
            for message in self.gateway.messages
            if isinstance(message, TransactionalMessage)
        ]
        if not messages:
            raise AssertionError("No sign-in code email was sent.")
        match = CODE_PATTERN.search(messages[-1].text_body)
        if match is None:
            raise AssertionError("The sign-in email has no 6-digit code.")
        return match.group(1)

    def unsubscribe_url_for(self, message: RenderedMessage) -> str:
        match = UNSUBSCRIBE_PATTERN.search(message.text_body)
        if match is None:
            raise AssertionError("The delivered email has no unsubscribe link.")
        return match.group(0).replace(self.public_base_url, self.base_url, 1)

    def campaign_with_status(self, status: CampaignStatus) -> Campaign | None:
        matches = [
            campaign
            for campaign in self.campaigns.list_recent(1000)
            if campaign.status is status
        ]
        if not matches:
            return None
        return max(
            matches, key=lambda campaign: (campaign.created_at, int(campaign.id))
        )

    def campaign_rows(self, campaign_id: CampaignId) -> tuple[Recipient, ...]:
        return self.recipients.list_for_campaign(campaign_id)

    def status_count(self, campaign_id: CampaignId, status: RecipientStatus) -> int:
        return self.recipients.count_by_status(campaign_id).get(status, 0)

    def next_scheduled(self) -> Recipient:
        rows = [
            row
            for campaign in self.campaigns.list_recent(1000)
            if campaign.status is CampaignStatus.SCHEDULED
            for row in self.recipients.list_for_campaign(campaign.id)
            if row.status is RecipientStatus.SCHEDULED and row.send_at is not None
        ]
        if not rows:
            raise AssertionError("No scheduled recipient remains.")
        return min(rows, key=lambda row: (row.send_at or START, int(row.id)))

    def scheduled_rows(self) -> tuple[Recipient, ...]:
        return tuple(
            row
            for campaign in self.campaigns.list_recent(1000)
            if campaign.status is CampaignStatus.SCHEDULED
            for row in self.recipients.list_for_campaign(campaign.id)
            if row.status is RecipientStatus.SCHEDULED
        )


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def driver_settings(work_dir: Path, port: int) -> Settings:
    password_hash = Argon2PasswordHasher().hash(ADMIN_PASSWORD)
    return settings_from_mapping(
        {
            "SEND_TIMEZONE": "America/New_York",
            "POSTAL_ADDRESS": POSTAL_ADDRESS,
            "COMPANY_NAME": COMPANY_NAME,
            "SENDER_ADDRESS": "sender@send.example.com",
            "REPLY_TO_ADDRESS": "reply@example.com",
            "PUBLIC_BASE_URL": f"https://127.0.0.1:{port}",
            "UNSUBSCRIBE_SECRET": "driver-unsubscribe-secret-0123456789abcdef",
            "CLIENT_EMAIL": CLIENT_EMAIL,
            "ADMIN_PASSWORD_HASH": password_hash,
            "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:events",
            "AWS_REGION": "us-east-1",
            "DATABASE_PATH": str(work_dir / "mailer.db"),
            "BACKUP_DIRECTORY": str(work_dir / "backups"),
            "COOKIE_SECURE": "false",
            "MAILER_GATEWAY": "fake",
        }
    )


def start_harness(work_dir: Path) -> DriverHarness:
    port = free_port()
    settings = driver_settings(work_dir, port)
    clock = MutableClock(START)
    database = open_database(settings, clock)
    gateway = FakeMailGateway()
    runtime = build_app_runtime(
        settings,
        database,
        RuntimeAdapters(gateway=gateway, clock=clock, rng=DriverRng(RNG_SEED)),
        worker_enabled=False,
    )
    config = uvicorn.Config(
        runtime.app, host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    wait_until_started(server)
    return DriverHarness(
        settings=settings,
        database=database,
        runtime=runtime,
        clock=clock,
        gateway=gateway,
        server=server,
        thread=thread,
        base_url=f"http://127.0.0.1:{port}",
        public_base_url=settings.public_base_url,
        campaigns=SqliteCampaignRepository(database),
        recipients=SqliteRecipientRepository(database),
        suppressions=SqliteSuppressionRepository(database),
        audit=SqliteAuditRepository(database),
    )


def wait_until_started(server: uvicorn.Server) -> None:
    for _ in range(STARTUP_POLLS):
        if server.started:
            return
        Event().wait(POLL_SECONDS)
    raise RuntimeError("The driver web server did not start.")
