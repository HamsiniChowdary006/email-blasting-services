import re
from pathlib import Path

from mailer.domain.records import UserRole
from mailer.domain.states import RecipientStatus


def test_recipient_status_check_matches_recipient_status_enum() -> None:
    schema = Path("src/mailer/infra/db/migrations/0001_initial.sql").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r"CREATE TABLE recipients .*?status TEXT NOT NULL "
        r"CHECK\(status IN \(([^)]+)\)\)",
        schema,
        re.DOTALL,
    )

    assert match is not None
    listed = tuple(value.strip("'") for value in match.group(1).split(","))
    assert listed == tuple(status.value for status in RecipientStatus)


def test_user_role_check_matches_user_role_enum() -> None:
    schema = Path("src/mailer/infra/db/migrations/0001_initial.sql").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r"CREATE TABLE users .*?role TEXT NOT NULL CHECK\(role IN \(([^)]+)\)\)",
        schema,
        re.DOTALL,
    )

    assert match is not None
    listed = tuple(value.strip("'") for value in match.group(1).split(","))
    assert listed == tuple(role.value for role in UserRole)
