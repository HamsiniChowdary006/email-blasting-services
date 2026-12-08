from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo

from mailer.domain.values import RecipientId


@dataclass(frozen=True)
class SchedulerConfig:
    timezone: ZoneInfo
    window_start: time
    window_end: time
    sending_days: tuple[int, ...]
    daily_cap: int
    min_batch: int
    max_batch: int
    min_gap_seconds: int
    max_per_hour: int
    ramp_caps: tuple[int, ...]
    ramp_enabled: bool


@dataclass(frozen=True)
class PlanRequest:
    recipient_ids: Sequence[RecipientId]
    existing_load: Mapping[date, int]
    first_send_day: date | None
    now: datetime


@dataclass(frozen=True)
class ScheduledSend:
    recipient_id: RecipientId
    send_at: datetime
    batch_index: int


@dataclass(frozen=True)
class Plan:
    sends: tuple[ScheduledSend, ...]
    unplaced: tuple[RecipientId, ...]
    first_send_day: date | None
