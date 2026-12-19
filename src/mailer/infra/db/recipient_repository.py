import sqlite3
from collections.abc import Sequence
from datetime import datetime

from mailer.domain.errors import ProgrammerError
from mailer.domain.records import (
    AttemptResult,
    ClaimedRecipient,
    ClaimOutcome,
    ClaimRequest,
    ListType,
    NewRecipient,
    Recipient,
    TransitionRequest,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.states import transition as valid_transition
from mailer.domain.values import (
    CampaignId,
    EmailAddress,
    ProviderMessageId,
    RecipientId,
    SendAttemptId,
)
from mailer.infra.db.database import Database
from mailer.infra.db.repository_support import parse_timestamp, utc_timestamp


class SqliteRecipientRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def add_many(self, campaign_id: CampaignId, rows: Sequence[NewRecipient]) -> None:
        with self.database.transaction():
            self.database.connection.executemany(
                (
                    "INSERT INTO "
                    "recipients(campaign_id,email,first_name,last_name,"
                    "company,list_type,status) "
                    "VALUES (?,?,?,?,?,?,?)"
                ),
                tuple(
                    (
                        campaign_id,
                        r.email.value,
                        r.first_name,
                        r.last_name,
                        r.company,
                        r.list_type.value,
                        "pending",
                    )
                    for r in rows
                ),
            )
            self.database.connection.execute(
                "UPDATE campaigns SET total = total + ? WHERE id = ?",
                (len(rows), campaign_id),
            )

    def get(self, recipient_id: RecipientId) -> Recipient | None:
        row = self.database.connection.execute(
            "SELECT * FROM recipients WHERE id = ?", (recipient_id,)
        ).fetchone()
        return row_to_recipient(row) if row is not None else None

    def list_for_campaign(self, campaign_id: CampaignId) -> tuple[Recipient, ...]:
        rows = self.database.connection.execute(
            "SELECT * FROM recipients WHERE campaign_id = ? ORDER BY id", (campaign_id,)
        ).fetchall()
        return tuple(row_to_recipient(row) for row in rows)

    def count_by_status(self, campaign_id: CampaignId) -> dict[RecipientStatus, int]:
        rows = self.database.connection.execute(
            (
                "SELECT status, COUNT(*) AS count FROM recipients WHERE campaign_id "
                "= ? GROUP BY status"
            ),
            (campaign_id,),
        ).fetchall()
        return {RecipientStatus(str(r["status"])): int(r["count"]) for r in rows}

    def planned_send_times(
        self, start: datetime, end: datetime
    ) -> tuple[datetime, ...]:
        rows = self.database.connection.execute(
            (
                "SELECT send_at FROM recipients WHERE send_at >= ? AND send_at < ? "
                "ORDER BY send_at,id"
            ),
            (utc_timestamp(start), utc_timestamp(end)),
        ).fetchall()
        return tuple(
            parse_required(r["send_at"]) for r in rows if r["send_at"] is not None
        )

    def schedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None:
        with self.database.transaction():
            self.database.connection.executemany(
                (
                    "UPDATE recipients SET status = ?, send_at = ? WHERE id = ? AND "
                    "status = ?"
                ),
                tuple(
                    ("scheduled", utc_timestamp(at), ident, "pending")
                    for ident, at in assignments
                ),
            )

    def reschedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None:
        with self.database.transaction():
            self.database.connection.executemany(
                ("UPDATE recipients SET send_at = ? WHERE id = ? AND status = ?"),
                tuple(
                    (utc_timestamp(at), ident, "scheduled") for ident, at in assignments
                ),
            )

    def count_claimed_between(self, start: datetime, end: datetime) -> int:
        row = self.database.connection.execute(
            (
                "SELECT COUNT(*) AS count FROM recipients WHERE status IN "
                "('sending','sent','needs_review','bounced','complained') AND "
                "claimed_at >= ? AND claimed_at < ?"
            ),
            (utc_timestamp(start), utc_timestamp(end)),
        ).fetchone()
        return int(row["count"])

    def outcome_counts_between(
        self, start: datetime, end: datetime
    ) -> dict[RecipientStatus, int]:
        rows = self.database.connection.execute(
            (
                "SELECT status, COUNT(*) AS count FROM recipients WHERE status IN "
                "('sent','bounced','complained') AND claimed_at >= ? "
                "AND claimed_at < ? GROUP BY status"
            ),
            (utc_timestamp(start), utc_timestamp(end)),
        ).fetchall()
        return {RecipientStatus(str(r["status"])): int(r["count"]) for r in rows}

    def transition(self, request: TransitionRequest) -> bool:
        valid_transition(request.expected_from, request.to)
        with self.database.transaction():
            cursor = self.database.connection.execute(
                (
                    "UPDATE recipients SET status = ?, send_at = ? WHERE id = ? AND "
                    "status = ?"
                ),
                (
                    request.to.value,
                    stamp_or_none(request.send_at),
                    request.recipient_id,
                    request.expected_from.value,
                ),
            )
        return cursor.rowcount == 1

    def claim_due(self, request: ClaimRequest) -> ClaimOutcome:
        claimed: list[ClaimedRecipient] = []
        suppressed: list[RecipientId] = []
        with self.database.transaction():
            count = self.claimed_count(request)
            rows = self.database.connection.execute(
                (
                    "SELECT r.* FROM recipients r JOIN campaigns c ON c.id = "
                    "r.campaign_id WHERE r.status = ? AND r.send_at <= ? AND "
                    "c.status = ? ORDER BY r.send_at,r.id"
                ),
                ("scheduled", utc_timestamp(request.now), "scheduled"),
            ).fetchall()
            for row in rows:
                if len(claimed) >= request.limit or count >= request.day_cap:
                    break
                recipient = row_to_recipient(row)
                if (
                    self.database.connection.execute(
                        "SELECT 1 FROM suppressions WHERE email = ?",
                        (recipient.email.value,),
                    ).fetchone()
                    is not None
                ):
                    self.database.connection.execute(
                        "UPDATE recipients SET status = ? WHERE id = ? AND status = ?",
                        ("suppressed", recipient.id, "scheduled"),
                    )
                    suppressed.append(recipient.id)
                    continue
                cursor = self.database.connection.execute(
                    (
                        "UPDATE recipients SET status = ?, claimed_at = ? WHERE id = "
                        "? AND status = ?"
                    ),
                    ("sending", utc_timestamp(request.now), recipient.id, "scheduled"),
                )
                if cursor.rowcount == 1:
                    attempt = self.database.connection.execute(
                        (
                            "INSERT INTO send_attempts(recipient_id,started_at) "
                            "VALUES (?,?)"
                        ),
                        (recipient.id, utc_timestamp(request.now)),
                    )
                    attempt_id = attempt.lastrowid
                    if attempt_id is None:
                        raise ProgrammerError("Insert did not return a row id.")
                    claimed.append(
                        ClaimedRecipient(recipient, SendAttemptId(attempt_id))
                    )
                    count += 1
        return ClaimOutcome(tuple(claimed), tuple(suppressed))

    def finish_attempt(self, result: AttemptResult) -> None:
        with self.database.transaction():
            row = self.database.connection.execute(
                (
                    "SELECT recipient_id FROM send_attempts WHERE id = ? AND outcome "
                    "IS NULL"
                ),
                (result.attempt_id,),
            ).fetchone()
            if row is None:
                raise ProgrammerError("Attempt is already finished.")
            self.database.connection.execute(
                (
                    "UPDATE send_attempts SET finished_at=?, outcome=?, "
                    "error_code=?, provider_message_id=? WHERE id=? AND outcome IS "
                    "NULL"
                ),
                (
                    utc_timestamp(result.finished_at),
                    result.outcome.value,
                    result.error_code,
                    result.provider_message_id,
                    result.attempt_id,
                ),
            )
            self.database.connection.execute(
                (
                    "UPDATE recipients SET status=?, send_at=?, "
                    "attempt_count=attempt_count + CASE WHEN ? IN "
                    "('sent','transient_error','permanent_error') THEN 1 ELSE 0 END, "
                    "last_error_code=?, provider_message_id=?, sent_at=? WHERE id=?"
                ),
                (
                    result.next_status.value,
                    stamp_or_none(result.next_send_at),
                    result.outcome.value,
                    result.error_code,
                    result.provider_message_id,
                    utc_timestamp(result.finished_at)
                    if result.next_status is RecipientStatus.SENT
                    else None,
                    row["recipient_id"],
                ),
            )

    def mark_stale_sending_for_review(self, now: datetime) -> int:
        with self.database.transaction():
            cursor = self.database.connection.execute(
                "UPDATE recipients SET status = ? WHERE status = ?",
                ("needs_review", "sending"),
            )
        return cursor.rowcount

    def resolve_needs_review(
        self,
        recipient_id: RecipientId,
        to_status: RecipientStatus,
        now: datetime,
        send_at: datetime | None = None,
    ) -> bool:
        valid_transition(RecipientStatus.NEEDS_REVIEW, to_status)
        with self.database.transaction():
            cursor = self.database.connection.execute(
                (
                    "UPDATE recipients SET status=?, send_at=?, sent_at=? WHERE id=? "
                    "AND status=?"
                ),
                (
                    to_status.value,
                    stamp_or_none(send_at),
                    utc_timestamp(now) if to_status is RecipientStatus.SENT else None,
                    recipient_id,
                    "needs_review",
                ),
            )
        return cursor.rowcount == 1

    def claimed_count(self, request: ClaimRequest) -> int:
        return self.count_claimed_between(request.day_start, request.day_end)


def row_to_recipient(row: sqlite3.Row) -> Recipient:
    return Recipient(
        RecipientId(int(row["id"])),
        CampaignId(int(row["campaign_id"])),
        EmailAddress(str(row["email"])),
        str(row["first_name"]),
        str(row["last_name"]),
        str(row["company"]),
        ListType(str(row["list_type"])),
        RecipientStatus(str(row["status"])),
        parse_or_none(row["send_at"]),
        parse_or_none(row["claimed_at"]),
        int(row["attempt_count"]),
        str_or_none(row["last_error_code"]),
        message_id_or_none(row["provider_message_id"]),
        parse_or_none(row["sent_at"]),
    )


def parse_or_none(value: object) -> datetime | None:
    return parse_timestamp(str(value)) if value is not None else None


def stamp_or_none(value: datetime | None) -> str | None:
    return utc_timestamp(value) if value is not None else None


def parse_required(value: object) -> datetime:
    parsed = parse_timestamp(str(value))
    if parsed is None:
        raise ProgrammerError("Stored timestamp is missing.")
    return parsed


def message_id_or_none(value: object) -> ProviderMessageId | None:
    return ProviderMessageId(str(value)) if value is not None else None


def str_or_none(value: object) -> str | None:
    return str(value) if value is not None else None
