import sqlite3
from datetime import datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.records import Campaign, CampaignStatus, NewCampaign
from mailer.domain.values import CampaignId
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import parse_timestamp, utc_timestamp


class SqliteCampaignRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create(self, campaign: NewCampaign) -> CampaignId:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "INSERT INTO campaigns("
                "created_at, name, source_filename, subject_snapshot, "
                "body_snapshot, status"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (
                    utc_timestamp(campaign.created_at),
                    campaign.name,
                    campaign.source_filename,
                    campaign.subject,
                    campaign.body,
                    CampaignStatus.DRAFT.value,
                ),
            )
        if cursor.lastrowid is None:
            raise ProgrammerError("Campaign insert did not return an id.")
        return CampaignId(cursor.lastrowid)

    def get(self, campaign_id: CampaignId) -> Campaign | None:
        row = self.database.connection.execute(
            "SELECT id, created_at, name, source_filename, subject_snapshot, "
            "body_snapshot, status, total FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
        return campaign_from_row(row) if row is not None else None

    def set_status(self, campaign_id: CampaignId, status: CampaignStatus) -> None:
        with self.database.transaction():
            self.database.connection.execute(
                "UPDATE campaigns SET status = ? WHERE id = ?",
                (status.value, campaign_id),
            )

    def list_recent(self, limit: int) -> tuple[Campaign, ...]:
        rows = self.database.connection.execute(
            "SELECT id, created_at, name, source_filename, subject_snapshot, "
            "body_snapshot, status, total FROM campaigns "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return tuple(campaign_from_row(row) for row in rows)


def campaign_from_row(row: sqlite3.Row) -> Campaign:
    return Campaign(
        CampaignId(int(row["id"])),
        required_timestamp(str(row["created_at"])),
        str(row["name"]),
        str(row["source_filename"]),
        str(row["subject_snapshot"]),
        str(row["body_snapshot"]),
        CampaignStatus(str(row["status"])),
        int(row["total"]),
    )


def required_timestamp(value: str) -> datetime:
    timestamp = parse_timestamp(value)
    if timestamp is None:
        raise ProgrammerError("Campaign timestamp is required.")
    return timestamp
