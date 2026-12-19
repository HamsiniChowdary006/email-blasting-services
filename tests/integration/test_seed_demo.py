from dataclasses import replace
from pathlib import Path

from tests.fakes.service_env import make_service_env

from mailer.domain.errors import Ok
from service.application.licensing import issue_for_account
from service.config import settings_from_mapping
from service.domain.records import AccountStatus
from service.infra.db import ServiceDatabase
from service.infra.repositories import SqliteAccountRepository
from service.seed_demo import DEMO_EMAIL, guard_issues, seed_demo_account


def local_values(tmp_path: Path) -> dict[str, str]:
    return {
        "SERVICE_APP_SECRET": "test-secret-at-least-32-characters-long",
        "SERVICE_ADMIN_TOKEN": "test-admin-token-24-chars",
        "SERVICE_OTP_PROVIDER": "dev",
        "SERVICE_HOST": "127.0.0.1",
        "SERVICE_COOKIE_SECURE": "false",
        "SERVICE_DATABASE_PATH": str(tmp_path / "service.db"),
        "SERVICE_ALLOW_DEMO_SEED": "true",
    }


def test_seed_creates_approved_licensed_account_idempotently(tmp_path: Path) -> None:
    settings = settings_from_mapping(local_values(tmp_path))
    first = seed_demo_account(settings)
    second = seed_demo_account(settings)
    assert first.id == second.id
    assert second.business_email == DEMO_EMAIL
    assert second.status is AccountStatus.APPROVED
    assert second.email_verified is True
    assert second.domain_verified is True
    database = ServiceDatabase(settings.database_path)
    accounts = SqliteAccountRepository(database).list_all()
    assert len(accounts) == 1
    env = make_service_env(tmp_path)
    env.deps = replace(env.deps, accounts=SqliteAccountRepository(database))
    grant = issue_for_account(env.deps, second)
    assert isinstance(grant, Ok)


def test_guard_refuses_production_like_config(tmp_path: Path) -> None:
    values = local_values(tmp_path)
    assert guard_issues(values) == ()
    assert guard_issues({**values, "SERVICE_OTP_PROVIDER": "resend"})
    assert guard_issues({**values, "SERVICE_OTP_PROVIDER": "ses"})
    assert guard_issues({**values, "SERVICE_HOST": "0.0.0.0"})
    without_flag = dict(values)
    del without_flag["SERVICE_ALLOW_DEMO_SEED"]
    assert guard_issues(without_flag)
