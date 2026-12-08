from datetime import UTC, datetime

from mailer.domain.errors import ProgrammerError


def utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ProgrammerError("Repository timestamps must be aware.")
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def required_timestamp(value: str) -> datetime:
    timestamp = parse_timestamp(value)
    if timestamp is None:
        raise ProgrammerError("Stored timestamp is required.")
    return timestamp


def str_or_none(value: object) -> str | None:
    return str(value) if value is not None else None
