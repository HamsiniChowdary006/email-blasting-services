import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Mapping, Sequence
from urllib.parse import urlparse

from mailer.config import process_environment
from mailer.desktop import desktop_paths
from mailer.domain.records import (
    CampaignStatus,
    NewCampaign,
    NewRecipient,
    SuppressionReason,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.user_config import (
    DailyCap,
    DomainName,
    SesRegion,
    UserConfig,
)
from mailer.domain.values import CampaignId, EmailAddress
from mailer.infra.db.app_state_repository import SqliteAppStateRepository
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.repository_support import utc_timestamp
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.infra.db.template_repository import SqliteTemplateRepository
from mailer.infra.db.user_config_repository import SqliteUserConfigRepository
from mailer.infra.system.clock import SystemClock
from mailer.resources import migrations_directory
from mailer.seed_demo_data import (
    NEWSLETTER_TEMPLATE,
    OFFER_TEMPLATE,
    WELCOME_TEMPLATE,
    DemoTemplate,
    demo_contacts,
)

ALLOW_FLAG = "SERVICE_ALLOW_DEMO_SEED"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEMO_SOURCE_PREFIX = "demo-seed-"


@dataclass(frozen=True)
class DemoSeedSummary:
    campaigns: int
    contacts: int
    suppressions: int
    sent_today: int


@dataclass(frozen=True)
class CampaignPlan:
    name: str
    source_filename: str
    template: DemoTemplate
    status: CampaignStatus
    created_at: datetime
    contacts: tuple[NewRecipient, ...]
    outcomes: tuple[tuple[RecipientStatus, int, datetime], ...]


def guard_issues(values: Mapping[str, str]) -> tuple[str, ...]:
    issues: list[str] = []
    if values.get(ALLOW_FLAG, "").strip().lower() != "true":
        issues.append(f"{ALLOW_FLAG}: set to true to seed local demo data.")
    if values.get("CLAIMS_MAILER_GATEWAY", "").strip().lower() != "fake":
        issues.append(
            "CLAIMS_MAILER_GATEWAY: demo data is local-only; use fake, never ses."
        )
    service_url = values.get("CLAIMS_MAILER_ACCOUNT_SERVICE_URL", "").strip()
    if service_url and urlparse(service_url).hostname not in LOOPBACK_HOSTS:
        issues.append(
            "CLAIMS_MAILER_ACCOUNT_SERVICE_URL: demo data requires a "
            "loopback account service."
        )
    return tuple(issues)


def seed_demo_data(database: Database, now: datetime) -> DemoSeedSummary:
    campaigns = SqliteCampaignRepository(database)
    recipients = SqliteRecipientRepository(database)
    audit = SqliteAuditRepository(database)
    with database.transaction():
        remove_previous_demo(database)
        SqliteUserConfigRepository(database).save(demo_config(), now)
        SqliteTemplateRepository(database).save(
            NEWSLETTER_TEMPLATE.subject, NEWSLETTER_TEMPLATE.body, now
        )
        plans = campaign_plans(now)
        created: list[tuple[CampaignPlan, CampaignId]] = []
        for plan in plans:
            campaign_id = campaigns.create(
                NewCampaign(
                    name=plan.name,
                    source_filename=plan.source_filename,
                    subject=plan.template.subject,
                    body=plan.template.body,
                    created_at=plan.created_at,
                )
            )
            recipients.add_many(campaign_id, plan.contacts)
            apply_outcomes(database, campaign_id, plan)
            campaigns.set_status(campaign_id, plan.status)
            created.append((plan, campaign_id))
        suppression_count = seed_suppressions(database, created, now)
        app_state = SqliteAppStateRepository(database)
        app_state.set_paused(False)
        app_state.set_paused_by_guard(False)
        app_state.set_first_send_day((now - timedelta(days=10)).date())
    audit.append(
        now,
        "developer",
        "local_demo_data_seeded",
        {"campaigns": str(len(created)), "source": "localhost only"},
    )
    audit.append(
        now - timedelta(days=9),
        "system",
        "sending_auto_paused_guard",
        {"reason": "demo example", "bounce_rate": "0.083"},
    )
    audit.append(
        now - timedelta(days=9, hours=-2),
        "client",
        "sending_resumed",
        {"reason": "demo example reviewed"},
    )
    return DemoSeedSummary(
        campaigns=len(created),
        contacts=sum(len(plan.contacts) for plan, _ in created),
        suppressions=suppression_count,
        sent_today=40,
    )


def demo_config() -> UserConfig:
    return UserConfig(
        business_name="Demo Business",
        business_domain=DomainName("demo.example.com"),
        from_name="Demo Business",
        from_address=EmailAddress("hello@demo.example.com"),
        reply_to_address=EmailAddress("support@demo.example.com"),
        postal_address="Demo Business, 1 Example Street, Hyderabad 500001",
        daily_cap=DailyCap(300),
        ses_region=SesRegion("ap-south-1"),
        ses_access_key_id=None,
    )


def campaign_plans(now: datetime) -> tuple[CampaignPlan, ...]:
    day_start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today_at = max(day_start + timedelta(minutes=30), now - timedelta(hours=3))
    return (
        CampaignPlan(
            name="Welcome series (demo)",
            source_filename="demo-seed-welcome.csv",
            template=WELCOME_TEMPLATE,
            status=CampaignStatus.COMPLETED,
            created_at=now - timedelta(days=10),
            contacts=demo_contacts(120, 0),
            outcomes=(
                (RecipientStatus.SENT, 113, now - timedelta(days=10)),
                (RecipientStatus.BOUNCED, 5, now - timedelta(days=10)),
                (RecipientStatus.COMPLAINED, 1, now - timedelta(days=10)),
                (RecipientStatus.SUPPRESSED, 1, now - timedelta(days=10)),
            ),
        ),
        CampaignPlan(
            name="Monthly newsletter (demo)",
            source_filename="demo-seed-newsletter.csv",
            template=NEWSLETTER_TEMPLATE,
            status=CampaignStatus.COMPLETED,
            created_at=now - timedelta(days=2),
            contacts=demo_contacts(100, 120),
            outcomes=(
                (RecipientStatus.SENT, 97, now - timedelta(days=2)),
                (RecipientStatus.BOUNCED, 3, now - timedelta(days=2)),
            ),
        ),
        CampaignPlan(
            name="Seasonal offer (demo)",
            source_filename="demo-seed-offer.csv",
            template=OFFER_TEMPLATE,
            status=CampaignStatus.SCHEDULED,
            created_at=now - timedelta(hours=5),
            contacts=demo_contacts(100, 220),
            outcomes=(
                (RecipientStatus.SENT, 40, sent_today_at),
                (RecipientStatus.SCHEDULED, 45, now + timedelta(hours=2)),
                (RecipientStatus.SCHEDULED, 15, now + timedelta(days=1)),
            ),
        ),
        CampaignPlan(
            name="Paused example: list quality check (demo)",
            source_filename="demo-seed-paused.csv",
            template=NEWSLETTER_TEMPLATE,
            status=CampaignStatus.PAUSED,
            created_at=now - timedelta(days=9),
            contacts=demo_contacts(60, 320),
            outcomes=(
                (RecipientStatus.SENT, 20, now - timedelta(days=9)),
                (RecipientStatus.SCHEDULED, 40, now + timedelta(days=2)),
            ),
        ),
        CampaignPlan(
            name="Next offer draft (demo)",
            source_filename="demo-seed-draft.csv",
            template=OFFER_TEMPLATE,
            status=CampaignStatus.DRAFT,
            created_at=now - timedelta(hours=1),
            contacts=demo_contacts(45, 380),
            outcomes=((RecipientStatus.PENDING, 45, now),),
        ),
    )


def apply_outcomes(
    database: Database, campaign_id: CampaignId, plan: CampaignPlan
) -> None:
    rows = database.connection.execute(
        "SELECT id FROM recipients WHERE campaign_id = ? ORDER BY id",
        (campaign_id,),
    ).fetchall()
    ids = [int(row["id"]) for row in rows]
    position = 0
    for status, count, moment in plan.outcomes:
        for offset in range(count):
            recipient_id = ids[position]
            position += 1
            stamp = moment + timedelta(minutes=offset * 2)
            database.connection.execute(
                "UPDATE recipients SET status = ?, send_at = ?, "
                "claimed_at = ?, sent_at = ?, attempt_count = ?, "
                "provider_message_id = ? WHERE id = ?",
                outcome_values(status, stamp, recipient_id),
            )


def outcome_values(
    status: RecipientStatus, stamp: datetime, recipient_id: int
) -> tuple[str, str | None, str | None, str | None, int, str | None, int]:
    if status in (RecipientStatus.PENDING, RecipientStatus.SUPPRESSED):
        return (status.value, None, None, None, 0, None, recipient_id)
    if status is RecipientStatus.SCHEDULED:
        return (status.value, utc_timestamp(stamp), None, None, 0, None, recipient_id)
    return (
        status.value,
        utc_timestamp(stamp),
        utc_timestamp(stamp),
        utc_timestamp(stamp),
        1,
        f"demo-message-{recipient_id}",
        recipient_id,
    )


def seed_suppressions(
    database: Database,
    created: Sequence[tuple[CampaignPlan, CampaignId]],
    now: datetime,
) -> int:
    suppressions = SqliteSuppressionRepository(database)
    welcome_id = created[0][1]
    newsletter_id = created[1][1]
    entries = (
        (created[0][0].contacts[113], SuppressionReason.HARD_BOUNCE, welcome_id, 10),
        (created[0][0].contacts[114], SuppressionReason.HARD_BOUNCE, welcome_id, 10),
        (created[0][0].contacts[115], SuppressionReason.HARD_BOUNCE, welcome_id, 10),
        (created[0][0].contacts[116], SuppressionReason.HARD_BOUNCE, welcome_id, 10),
        (created[0][0].contacts[117], SuppressionReason.HARD_BOUNCE, welcome_id, 10),
        (created[0][0].contacts[118], SuppressionReason.COMPLAINT, welcome_id, 10),
        (created[0][0].contacts[119], SuppressionReason.UNSUBSCRIBED, welcome_id, 10),
        (created[0][0].contacts[0], SuppressionReason.UNSUBSCRIBED, welcome_id, 9),
        (created[0][0].contacts[1], SuppressionReason.UNSUBSCRIBED, welcome_id, 8),
        (created[1][0].contacts[97], SuppressionReason.HARD_BOUNCE, newsletter_id, 2),
        (created[1][0].contacts[98], SuppressionReason.HARD_BOUNCE, newsletter_id, 2),
        (created[1][0].contacts[99], SuppressionReason.HARD_BOUNCE, newsletter_id, 2),
        (created[1][0].contacts[2], SuppressionReason.UNSUBSCRIBED, newsletter_id, 1),
    )
    for contact, reason, campaign_id, days_ago in entries:
        suppressions.add(
            contact.email, reason, now - timedelta(days=days_ago), campaign_id
        )
    return len(entries)


def remove_previous_demo(database: Database) -> None:
    rows = database.connection.execute(
        "SELECT id FROM campaigns WHERE source_filename LIKE ?",
        (DEMO_SOURCE_PREFIX + "%",),
    ).fetchall()
    for row in rows:
        campaign_id = int(row["id"])
        database.connection.execute(
            "DELETE FROM send_attempts WHERE recipient_id IN "
            "(SELECT id FROM recipients WHERE campaign_id = ?)",
            (campaign_id,),
        )
        database.connection.execute(
            "DELETE FROM import_skips WHERE campaign_id = ?", (campaign_id,)
        )
        database.connection.execute(
            "DELETE FROM suppressions WHERE source_campaign_id = ?",
            (campaign_id,),
        )
        database.connection.execute(
            "DELETE FROM recipients WHERE campaign_id = ?", (campaign_id,)
        )
        database.connection.execute(
            "DELETE FROM campaigns WHERE id = ?", (campaign_id,)
        )
    database.connection.execute(
        "DELETE FROM suppressions WHERE email LIKE ?",
        ("%@demo-contacts.example.com",),
    )


def main() -> int:
    values = process_environment()
    issues = guard_issues(values)
    if issues:
        sys.stderr.write("Demo data seed refused:\n")
        for issue in issues:
            sys.stderr.write(f"- {issue}\n")
        return 2
    paths = desktop_paths(values)
    database = Database(paths.database)
    now = SystemClock().now()
    apply_migrations(database, migrations_directory(), paths.backups, now)
    summary = seed_demo_data(database, now)
    sys.stdout.write(
        "Demo data ready (fictional example.com contacts only).\n"
        f"Campaigns: {summary.campaigns}; contacts: {summary.contacts}; "
        f"suppressions: {summary.suppressions}; "
        f"sent today: {summary.sent_today} of 300.\n"
        "Start the desktop app with CLAIMS_MAILER_GATEWAY=fake and log in "
        "as demo@demo.example.com.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
