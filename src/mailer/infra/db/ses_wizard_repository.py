import sqlite3
from datetime import datetime

from mailer.domain.ses_setup import SesWizardState
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import (
    parse_timestamp,
    str_or_none,
    utc_timestamp,
)


class SqliteSesWizardRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self) -> SesWizardState:
        row = self.database.connection.execute(
            "SELECT current_step, region, sending_subdomain, test_inbox, "
            "website_url, production_requested_at, simulator_success_at, "
            "simulator_bounce_at, simulator_complaint_at, "
            "simulator_error_code FROM ses_wizard_state WHERE id = 1"
        ).fetchone()
        return state_from_row(row) if row is not None else SesWizardState()

    def save(self, state: SesWizardState, now: datetime) -> None:
        values = (
            state.current_step,
            state.region,
            state.sending_subdomain,
            state.test_inbox,
            state.website_url,
            timestamp_or_none(state.production_requested_at),
            timestamp_or_none(state.simulator_success_at),
            timestamp_or_none(state.simulator_bounce_at),
            timestamp_or_none(state.simulator_complaint_at),
            state.simulator_error_code,
            utc_timestamp(now),
        )
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO ses_wizard_state(id, current_step, region, "
                "sending_subdomain, test_inbox, website_url, "
                "production_requested_at, simulator_success_at, "
                "simulator_bounce_at, simulator_complaint_at, "
                "simulator_error_code, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "current_step = excluded.current_step, "
                "region = excluded.region, "
                "sending_subdomain = excluded.sending_subdomain, "
                "test_inbox = excluded.test_inbox, "
                "website_url = excluded.website_url, "
                "production_requested_at = excluded.production_requested_at, "
                "simulator_success_at = excluded.simulator_success_at, "
                "simulator_bounce_at = excluded.simulator_bounce_at, "
                "simulator_complaint_at = excluded.simulator_complaint_at, "
                "simulator_error_code = excluded.simulator_error_code, "
                "updated_at = excluded.updated_at",
                values,
            )


def timestamp_or_none(value: datetime | None) -> str | None:
    return utc_timestamp(value) if value is not None else None


def state_from_row(row: sqlite3.Row) -> SesWizardState:
    return SesWizardState(
        current_step=int(row["current_step"]),
        region=str(row["region"]),
        sending_subdomain=str(row["sending_subdomain"]),
        test_inbox=str(row["test_inbox"]),
        website_url=str(row["website_url"]),
        production_requested_at=parse_timestamp(
            str_or_none(row["production_requested_at"])
        ),
        simulator_success_at=parse_timestamp(str_or_none(row["simulator_success_at"])),
        simulator_bounce_at=parse_timestamp(str_or_none(row["simulator_bounce_at"])),
        simulator_complaint_at=parse_timestamp(
            str_or_none(row["simulator_complaint_at"])
        ),
        simulator_error_code=str(row["simulator_error_code"]),
    )
