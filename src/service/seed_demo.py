import sys
from typing import Mapping

from mailer.infra.system.clock import SystemClock
from mailer.infra.system.secrets import SystemSecretSource
from service.config import (
    LOOPBACK_HOSTS,
    NON_DELIVERING_PROVIDERS,
    ServiceSettings,
    environment_mapping,
    settings_from_mapping,
)
from service.domain.activation import ActivationNotice, ChecklistEntry, ChecklistItem
from service.domain.records import (
    Account,
    AccountStatus,
    AuditRecord,
    NewAccount,
    encode_token,
    token_hash,
)
from service.infra.db import ServiceDatabase
from service.infra.repositories import AccountRepository
from service.infra.repositories_records import ActivationRepository, AuditRepository

DEMO_EMAIL = "demo@demo.example.com"
DEMO_DOMAIN = "demo.example.com"
ALLOW_FLAG = "SERVICE_ALLOW_DEMO_SEED"


class DemoSeedRefused(RuntimeError):
    pass


def guard_issues(values: Mapping[str, str]) -> tuple[str, ...]:
    issues: list[str] = []
    if values.get(ALLOW_FLAG, "").strip().lower() != "true":
        issues.append(f"{ALLOW_FLAG}: set to true to seed the local demo account.")
    provider = values.get("SERVICE_OTP_PROVIDER", "fake").strip().lower()
    if provider not in NON_DELIVERING_PROVIDERS:
        issues.append(
            "SERVICE_OTP_PROVIDER: demo seed is local-only; use dev or fake, "
            "never resend or ses."
        )
    host = values.get("SERVICE_HOST", "127.0.0.1").strip().lower()
    if host not in LOOPBACK_HOSTS:
        issues.append("SERVICE_HOST: demo seed requires a loopback bind.")
    if values.get("SERVICE_DATABASE_URL", "").strip():
        issues.append(
            "SERVICE_DATABASE_URL: demo seed is local SQLite only and "
            "never writes to Postgres."
        )
    return tuple(issues)


def seed_demo_account(settings: ServiceSettings) -> Account:
    if settings.database_url:
        raise DemoSeedRefused(
            "demo seed is local SQLite only and never writes to Postgres"
        )
    database = ServiceDatabase(settings.database_path)
    accounts = AccountRepository(database)
    audit = AuditRepository(database)
    now = SystemClock().now()
    secrets = SystemSecretSource()
    existing = accounts.get_by_email(DEMO_EMAIL)
    if existing is None:
        account_id = accounts.create(
            NewAccount(
                name="Demo User",
                business_name="Demo Business",
                business_email=DEMO_EMAIL,
                sending_domain=DEMO_DOMAIN,
                intended_use="Local demo testing only",
                domain_proof_value=encode_token(secrets.token_bytes(32)),
                account_token_hash=token_hash(encode_token(secrets.token_bytes(32))),
            ),
            now,
        )
    else:
        account_id = existing.id
    accounts.set_email_verified(account_id, now)
    accounts.set_domain_verified(account_id, now)
    accounts.set_risk(account_id, 0, "local_demo_seed", now)
    activation = ActivationRepository(database)
    for item in ChecklistItem:
        activation.save_checklist_entry(
            ChecklistEntry(account_id, item, "local demo seed", "local_demo_seed", now)
        )
    accounts.set_status(account_id, AccountStatus.APPROVED, "local_demo_seed", now)
    if activation.notice_for(account_id) is None:
        activation.save_notice(
            ActivationNotice(account_id, "local-demo-seed", "local_demo_seed", now)
        )
    audit.append(
        AuditRecord(account_id, now, "local_demo_seed", "demo_seeded", "localhost only")
    )
    seeded = accounts.get(account_id)
    if seeded is None:
        raise DemoSeedRefused("demo account vanished after seeding")
    return seeded


def main() -> int:
    values = environment_mapping()
    issues = guard_issues(values)
    if issues:
        sys.stderr.write("Demo seed refused:\n")
        for issue in issues:
            sys.stderr.write(f"- {issue}\n")
        return 2
    settings = settings_from_mapping(values)
    account = seed_demo_account(settings)
    sys.stdout.write(
        "Demo account ready (approved and licensed for local testing).\n"
        f"Login email: {account.business_email}\n"
        "Steps:\n"
        "1. Start the account service with SERVICE_OTP_PROVIDER=dev.\n"
        "2. Start the desktop app and choose 'Already have an account?'.\n"
        f"3. Enter {account.business_email} and request a login code.\n"
        "4. Read the code from the service terminal line starting 'DEV OTP'.\n"
        "5. Enter the code; sending is unlocked with the fake gateway.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
