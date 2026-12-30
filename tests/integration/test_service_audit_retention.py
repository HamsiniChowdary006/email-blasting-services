from datetime import UTC, datetime
from pathlib import Path

from service.domain.records import AuditRecord
from service.infra.db import ServiceDatabase
from service.infra.repositories_records import AuditRepository


def test_service_audit_log_prunes_entries_older_than_24_months_on_append(
    tmp_path: Path,
) -> None:
    database = ServiceDatabase(tmp_path / "service.db")
    repository = AuditRepository(database)
    try:
        repository.append(
            AuditRecord(
                None, datetime(2024, 12, 29, 12, tzinfo=UTC), "system", "too_old", ""
            )
        )
        repository.append(
            AuditRecord(
                None,
                datetime(2024, 12, 30, 12, tzinfo=UTC),
                "system",
                "exactly_24_months",
                "",
            )
        )
        repository.append(
            AuditRecord(
                None, datetime(2026, 12, 30, 12, tzinfo=UTC), "system", "current", ""
            )
        )
        actions = tuple(event.action for event in repository.list_recent(10))
    finally:
        database.close()

    assert actions == ("current", "exactly_24_months")
