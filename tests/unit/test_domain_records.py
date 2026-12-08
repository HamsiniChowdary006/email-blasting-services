import re
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import pytest

from mailer.domain.records import (
    AppState,
    AttemptOutcome,
    AttemptResult,
    AuditEntry,
    Campaign,
    CampaignStatus,
    ClaimedRecipient,
    ClaimOutcome,
    ClaimRequest,
    ListType,
    NewCampaign,
    NewRecipient,
    OtpChallenge,
    Recipient,
    SessionRecord,
    Suppression,
    SuppressionReason,
    TemplateRecord,
    TransitionRequest,
    User,
    UserRole,
)


def test_record_enums_match_schema_check_lists() -> None:
    schema = Path("src/mailer/infra/db/migrations/0001_initial.sql").read_text(
        encoding="utf-8"
    )

    assert check_values(schema, "campaigns", "status") == enum_values(CampaignStatus)
    assert check_values(schema, "recipients", "list_type") == enum_values(ListType)
    assert check_values(schema, "suppressions", "reason") == enum_values(
        SuppressionReason
    )
    assert check_values(schema, "send_attempts", "outcome") == enum_values(
        AttemptOutcome
    )
    assert check_values(schema, "users", "role") == enum_values(UserRole)


def test_records_are_frozen() -> None:
    campaign = NewCampaign(
        "Name", "rows.csv", "Subject", "Body", datetime(2026, 1, 1, tzinfo=UTC)
    )

    with pytest.raises(FrozenInstanceError):
        campaign.__setattr__("name", "Changed")


def test_all_records_are_frozen_dataclasses() -> None:
    record_types = (
        Campaign,
        NewCampaign,
        NewRecipient,
        Recipient,
        ClaimRequest,
        ClaimedRecipient,
        ClaimOutcome,
        TransitionRequest,
        AttemptResult,
        Suppression,
        TemplateRecord,
        AppState,
        AuditEntry,
        User,
        OtpChallenge,
        SessionRecord,
    )

    assert all(record_type.__dataclass_params__.frozen for record_type in record_types)  # type: ignore[union-attr]


def enum_values(enum_type: type[Enum]) -> tuple[str, ...]:
    return tuple(str(value.value) for value in enum_type)


def check_values(schema: str, table: str, column: str) -> tuple[str, ...]:
    match = re.search(
        rf"CREATE TABLE {table} .*?{column} TEXT(?: NOT NULL)? "
        rf"CHECK\({column}(?: IS NULL OR {column})? IN \(([^)]+)\)\)",
        schema,
        re.DOTALL,
    )
    assert match is not None
    return tuple(value.strip("'") for value in match.group(1).split(","))
