import sqlite3
from datetime import datetime

from mailer.domain.errors import Err, ProgrammerError
from mailer.domain.user_config import (
    MAX_DAILY_CAP,
    UserConfig,
    UserConfigDraft,
    parse_user_config,
)
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import utc_timestamp


class SqliteUserConfigRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self) -> UserConfig | None:
        row = self.database.connection.execute(
            "SELECT business_name, business_domain, from_name, from_address, "
            "reply_to_address, postal_address, daily_cap, ses_region, "
            "ses_access_key_id FROM user_config WHERE id = 1"
        ).fetchone()
        return config_from_row(row) if row is not None else None

    def save(self, config: UserConfig, now: datetime) -> None:
        values = (
            config.business_name,
            config.business_domain.value,
            config.from_name,
            config.from_address.value,
            config.reply_to_address.value,
            config.postal_address,
            config.daily_cap.value,
            config.ses_region.value,
            config.ses_access_key_id.value if config.ses_access_key_id else "",
            utc_timestamp(now),
        )
        with self.database.transaction():
            self.database.connection.execute(
                "INSERT INTO user_config(id, business_name, business_domain, "
                "from_name, from_address, reply_to_address, postal_address, "
                "daily_cap, ses_region, ses_access_key_id, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "business_name = excluded.business_name, "
                "business_domain = excluded.business_domain, "
                "from_name = excluded.from_name, "
                "from_address = excluded.from_address, "
                "reply_to_address = excluded.reply_to_address, "
                "postal_address = excluded.postal_address, "
                "daily_cap = excluded.daily_cap, "
                "ses_region = excluded.ses_region, "
                "ses_access_key_id = excluded.ses_access_key_id, "
                "updated_at = excluded.updated_at",
                values,
            )


def config_from_row(row: sqlite3.Row) -> UserConfig:
    draft = UserConfigDraft(
        business_name=str(row["business_name"]),
        business_domain=str(row["business_domain"]),
        from_name=str(row["from_name"]),
        from_address=str(row["from_address"]),
        reply_to_address=str(row["reply_to_address"]),
        postal_address=str(row["postal_address"]),
        daily_cap=str(min(int(row["daily_cap"]), MAX_DAILY_CAP)),
        ses_region=str(row["ses_region"]),
        ses_access_key_id=str(row["ses_access_key_id"]),
    )
    result = parse_user_config(draft)
    if isinstance(result, Err):
        fields = ", ".join(error.field for error in result.error)
        raise ProgrammerError(f"Stored user config is invalid: {fields}.")
    return result.value
