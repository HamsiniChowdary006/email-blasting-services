from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import ceil

from mailer.domain.errors import ProgrammerError
from mailer.domain.ports import Rng
from mailer.domain.schedule_types import (
    Plan,
    PlanRequest,
    ScheduledSend,
    SchedulerConfig,
)
from mailer.domain.values import RecipientId

START_BUFFER_SECONDS = 120
MIN_USABLE_SECONDS = 600
MAX_RESAMPLE_ATTEMPTS = 20
HORIZON_DAYS = 60


def plan_sends(request: PlanRequest, config: SchedulerConfig, rng: Rng) -> Plan:
    validate_request(request, config)
    pending = list(rng.shuffled(request.recipient_ids))
    sends: list[ScheduledSend] = []
    first_send_day = request.first_send_day
    local_now = request.now.astimezone(config.timezone)
    inputs = PlanningInputs(local_now, request, config, rng)
    for offset in range(HORIZON_DAYS):
        day = local_now.date() + timedelta(days=offset)
        placed, pending, first_send_day = plan_candidate_day(
            day, offset, inputs, pending, first_send_day
        )
        sends.extend(placed)
    return Plan(
        tuple(sorted(sends, key=lambda send: send.send_at)),
        tuple(pending),
        first_send_day,
    )


@dataclass(frozen=True)
class PlanningInputs:
    local_now: datetime
    request: PlanRequest
    config: SchedulerConfig
    rng: Rng


def plan_candidate_day(
    day: date,
    offset: int,
    inputs: PlanningInputs,
    pending: list[RecipientId],
    first_send_day: date | None,
) -> tuple[list[ScheduledSend], list[RecipientId], date | None]:
    if not pending or day.weekday() not in inputs.config.sending_days:
        return [], pending, first_send_day
    interval = usable_interval(
        day, inputs.local_now if offset == 0 else None, inputs.config
    )
    if interval is None:
        return [], pending, first_send_day
    start, seconds = interval
    capacity = day_capacity(
        day, first_send_day or day, seconds, inputs.request, inputs.config
    )
    if capacity == 0:
        return [], pending, first_send_day
    count = min(len(pending), capacity)
    placed, deferred = schedule_day(
        pending[:count], start, seconds, inputs.config, inputs.rng
    )
    return (
        placed,
        deferred + pending[count:],
        first_send_day or (day if placed else None),
    )


def validate_request(request: PlanRequest, config: SchedulerConfig) -> None:
    if request.now.tzinfo is None or request.now.utcoffset() is None:
        raise ProgrammerError("Scheduler requires an aware current time.")
    if len(set(request.recipient_ids)) != len(request.recipient_ids):
        raise ProgrammerError("Scheduler recipients must be unique.")
    if any(load < 0 for load in request.existing_load.values()):
        raise ProgrammerError("Scheduler existing load must not be negative.")
    if not valid_config(config):
        raise ProgrammerError("Scheduler configuration is invalid.")


def valid_config(config: SchedulerConfig) -> bool:
    return all(
        (
            config.window_start < config.window_end,
            bool(config.sending_days),
            config.daily_cap > 0,
            config.min_batch > 0,
            config.min_batch <= config.max_batch,
            config.min_gap_seconds >= 0,
            config.max_per_hour > 0,
            all(cap > 0 for cap in config.ramp_caps),
        )
    )


def usable_interval(
    day: date, local_now: datetime | None, config: SchedulerConfig
) -> tuple[datetime, int] | None:
    start = local_window_time(day, config.window_start, config)
    end = local_window_time(day, config.window_end, config)
    if local_now is not None:
        buffered = round_up_second(
            local_now.astimezone(UTC) + timedelta(seconds=START_BUFFER_SECONDS)
        )
        start = max(start, buffered)
    seconds = int((end - start).total_seconds())
    if seconds < MIN_USABLE_SECONDS:
        return None
    return start, seconds


def local_window_time(day: date, wall_time: time, config: SchedulerConfig) -> datetime:
    local = datetime.combine(day, wall_time, config.timezone).replace(fold=0)
    round_trip = local.astimezone(UTC).astimezone(config.timezone)
    return (
        round_trip.astimezone(UTC)
        if round_trip.time() != wall_time
        else local.astimezone(UTC)
    )


def round_up_second(value: datetime) -> datetime:
    if value.microsecond == 0:
        return value
    return value.replace(microsecond=0) + timedelta(seconds=1)


def day_capacity(
    day: date,
    first_send_day: date,
    seconds: int,
    request: PlanRequest,
    config: SchedulerConfig,
) -> int:
    cap = effective_cap(day, first_send_day, config)
    available = cap - request.existing_load.get(day, 0)
    gap_limit = seconds // (config.min_gap_seconds + 1)
    hourly_limit = (seconds * config.max_per_hour) // 3600
    return max(0, min(available, gap_limit, hourly_limit))


def effective_cap(day: date, first_send_day: date, config: SchedulerConfig) -> int:
    index = sending_days_between(first_send_day, day, config)
    ramp_cap = (
        config.ramp_caps[index] if index < len(config.ramp_caps) else config.daily_cap
    )
    return min(ramp_cap, config.daily_cap) if config.ramp_enabled else config.daily_cap


def sending_days_between(start: date, end: date, config: SchedulerConfig) -> int:
    return sum(
        (start + timedelta(days=offset)).weekday() in config.sending_days
        for offset in range((end - start).days)
    )


def schedule_day(
    recipients: list[RecipientId],
    start: datetime,
    seconds: int,
    config: SchedulerConfig,
    rng: Rng,
) -> tuple[list[ScheduledSend], list[RecipientId]]:
    for _ in range(MAX_RESAMPLE_ATTEMPTS):
        candidate = randomized_day(recipients, start, seconds, config, rng)
        if hourly_cap_holds(candidate, config.max_per_hour):
            return candidate, []
    return fallback_day(recipients, start, seconds, config)


def randomized_day(
    recipients: list[RecipientId],
    start: datetime,
    seconds: int,
    config: SchedulerConfig,
    rng: Rng,
) -> list[ScheduledSend]:
    sizes = rng.shuffled(batch_sizes(len(recipients), config, rng))
    sends: list[ScheduledSend] = []
    index = 0
    cumulative = 0
    for batch_index, size in enumerate(sizes):
        slot_start = (seconds * cumulative) // len(recipients)
        cumulative += size
        slot_end = (seconds * cumulative) // len(recipients)
        offsets = sorted_offsets(
            slot_end - slot_start, size, config.min_gap_seconds, rng
        )
        for position, offset in enumerate(offsets):
            sends.append(
                ScheduledSend(
                    recipients[index + position],
                    start + timedelta(seconds=slot_start + offset),
                    batch_index,
                )
            )
        index += size
    return sends


def batch_sizes(count: int, config: SchedulerConfig, rng: Rng) -> list[int]:
    if count < config.min_batch:
        return [count]
    minimum = ceil(count / config.max_batch)
    maximum = count // config.min_batch
    batches = rng.randint(minimum, maximum)
    sizes: list[int] = []
    remaining = count
    for index in range(batches):
        remaining_batches = batches - index - 1
        low = max(config.min_batch, remaining - remaining_batches * config.max_batch)
        high = min(config.max_batch, remaining - remaining_batches * config.min_batch)
        size = remaining if remaining_batches == 0 else rng.randint(low, high)
        sizes.append(size)
        remaining -= size
    return sizes


def sorted_offsets(length: int, size: int, gap: int, rng: Rng) -> list[int]:
    free = length - 1 - size * gap
    return [
        gap + offset + index * gap
        for index, offset in enumerate(
            sorted(rng.randint(0, free) for _ in range(size))
        )
    ]


def hourly_cap_holds(sends: list[ScheduledSend], maximum: int) -> bool:
    times = sorted(send.send_at for send in sends)
    return all(
        sum(start <= time < start + timedelta(hours=1) for time in times) <= maximum
        for start in times
    )


def fallback_day(
    recipients: list[RecipientId],
    start: datetime,
    seconds: int,
    config: SchedulerConfig,
) -> tuple[list[ScheduledSend], list[RecipientId]]:
    count = len(recipients)
    while count:
        sends = [
            ScheduledSend(
                recipient_id=recipient,
                send_at=start
                + timedelta(seconds=(seconds * (2 * index + 1)) // (2 * count)),
                batch_index=0,
            )
            for index, recipient in enumerate(recipients[:count])
        ]
        if gaps_hold(sends, config.min_gap_seconds) and hourly_cap_holds(
            sends, config.max_per_hour
        ):
            return sends, recipients[count:]
        count -= 1
    return [], recipients


def gaps_hold(sends: list[ScheduledSend], gap: int) -> bool:
    times = sorted(send.send_at for send in sends)
    return all(
        later - earlier >= timedelta(seconds=gap)
        for earlier, later in zip(times, times[1:], strict=False)
    )
