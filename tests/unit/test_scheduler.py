from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.fakes.rng import LowRng, SeededRng

from mailer.domain.errors import ProgrammerError
from mailer.domain.schedule_types import PlanRequest, SchedulerConfig
from mailer.domain.scheduler import (
    MIN_USABLE_SECONDS,
    fallback_day,
    local_window_time,
    plan_sends,
)
from mailer.domain.values import RecipientId


def config(**changes: object) -> SchedulerConfig:
    values: dict[str, object] = {
        "timezone": ZoneInfo("America/New_York"),
        "window_start": time(8),
        "window_end": time(18),
        "sending_days": (0, 1, 2, 3, 4),
        "daily_cap": 20,
        "min_batch": 3,
        "max_batch": 6,
        "min_gap_seconds": 20,
        "max_per_hour": 20,
        "ramp_caps": (5, 10, 15, 20),
        "ramp_enabled": True,
    }
    values.update(changes)
    return SchedulerConfig(**values)  # type: ignore[arg-type]


def request(count: int, now: datetime, **changes: object) -> PlanRequest:
    values: dict[str, object] = {
        "recipient_ids": tuple(RecipientId(index) for index in range(count)),
        "existing_load": {},
        "first_send_day": None,
        "now": now,
    }
    values.update(changes)
    return PlanRequest(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("now", "count", "expected_day"),
    [
        (datetime(2026, 3, 2, 8, tzinfo=UTC), 2, date(2026, 3, 2)),
        (datetime(2026, 3, 2, 8, tzinfo=UTC), 5, date(2026, 3, 2)),
        (datetime(2026, 3, 2, 20, tzinfo=UTC), 2, date(2026, 3, 2)),
        (datetime(2026, 3, 2, 23, tzinfo=UTC), 2, date(2026, 3, 3)),
        (datetime(2026, 3, 6, 23, tzinfo=UTC), 2, date(2026, 3, 9)),
        (datetime(2026, 3, 8, 12, tzinfo=UTC), 2, date(2026, 3, 9)),
        (datetime(2026, 11, 1, 12, tzinfo=UTC), 2, date(2026, 11, 2)),
    ],
)
def test_scheduler_worked_cases_place_on_expected_sending_day(
    now: datetime, count: int, expected_day: date
) -> None:
    plan = plan_sends(request(count, now), config(), SeededRng(7))

    assert len(plan.sends) == count
    assert {
        send.send_at.astimezone(config().timezone).date() for send in plan.sends
    } == {expected_day}


def test_start_near_window_end_rolls_remainder_to_following_day() -> None:
    now = datetime(2026, 3, 2, 22, 50, tzinfo=UTC)
    plan = plan_sends(request(10, now), config(), SeededRng(1))

    assert (
        len({send.send_at.astimezone(config().timezone).date() for send in plan.sends})
        > 1
    )


def test_existing_load_exhausts_today_and_horizon_exhaustion_returns_unplaced() -> None:
    now = datetime(2026, 3, 2, 13, tzinfo=UTC)
    today = now.astimezone(config().timezone).date()
    exhausted = plan_sends(
        request(2, now, existing_load={today: 20}), config(), SeededRng(2)
    )
    limited = plan_sends(
        request(20, now), config(sending_days=(0,), daily_cap=1), SeededRng(2)
    )

    assert {
        send.send_at.astimezone(config().timezone).date() for send in exhausted.sends
    } == {date(2026, 3, 3)}
    assert limited.unplaced


def test_ramp_applies_across_sending_days() -> None:
    now = datetime(2026, 3, 2, 13, tzinfo=UTC)
    plan = plan_sends(request(30, now), config(), SeededRng(3))
    counts: dict[date, int] = {}
    for send in plan.sends:
        day = send.send_at.astimezone(config().timezone).date()
        counts[day] = counts.get(day, 0) + 1

    assert list(counts.values())[:4] == [5, 10, 15]


def test_hourly_cap_uses_a_rolling_window_not_a_daily_total() -> None:
    now = datetime(2026, 3, 2, 13, tzinfo=UTC)
    scheduler_config = config(daily_cap=50, max_per_hour=10, ramp_enabled=False)
    recipient_count = 30
    plan = plan_sends(request(recipient_count, now), scheduler_config, SeededRng(5))
    times = sorted(send.send_at for send in plan.sends)

    assert len(plan.sends) == recipient_count
    assert {
        send.send_at.astimezone(scheduler_config.timezone).date() for send in plan.sends
    } == {date(2026, 3, 2)}
    assert all(
        sum(start <= moment < start + timedelta(hours=1) for moment in times)
        <= scheduler_config.max_per_hour
        for start in times
    )


def test_fallback_path_is_reachable_and_valid() -> None:
    now = datetime(2026, 3, 2, 13, tzinfo=UTC)
    plan = plan_sends(request(5, now), config(max_per_hour=1), LowRng())

    assert plan.sends[0].send_at - datetime(2026, 3, 2, 13, tzinfo=UTC) > timedelta(
        minutes=30
    )
    assert all(
        later.send_at - earlier.send_at >= timedelta(seconds=20)
        for earlier, later in zip(plan.sends, plan.sends[1:], strict=False)
    )


@settings(max_examples=500)
@given(
    st.integers(min_value=0, max_value=40),
    st.integers(min_value=0, max_value=1000),
    st.integers(min_value=0, max_value=23),
    st.integers(min_value=1, max_value=20),
    st.integers(min_value=0, max_value=60),
)
def test_scheduler_properties_hold_for_random_recipient_counts_and_seeds(
    count: int, seed: int, hour: int, daily_cap: int, minimum_gap: int
) -> None:
    now = datetime(2026, 3, 2, hour, tzinfo=UTC)
    source = request(count, now)
    scheduler_config = config(daily_cap=daily_cap, min_gap_seconds=minimum_gap)
    first = plan_sends(source, scheduler_config, SeededRng(seed))
    second = plan_sends(source, scheduler_config, SeededRng(seed))
    scheduled_ids = {send.recipient_id for send in first.sends}

    assert first == second
    assert scheduled_ids.isdisjoint(first.unplaced)
    assert scheduled_ids | set(first.unplaced) == set(source.recipient_ids)
    assert len(scheduled_ids) == len(first.sends)
    assert all(send.send_at.tzinfo is UTC for send in first.sends)
    assert all(
        later.send_at - earlier.send_at >= timedelta(seconds=minimum_gap)
        for earlier, later in zip(first.sends, first.sends[1:], strict=False)
        if earlier.send_at.astimezone(scheduler_config.timezone).date()
        == later.send_at.astimezone(scheduler_config.timezone).date()
    )


def test_scheduler_skips_today_when_usable_window_is_too_short() -> None:
    now = datetime(2026, 3, 2, 22, 59, tzinfo=UTC)
    short = config(window_end=time(18), window_start=time(17, 50))
    plan = plan_sends(request(1, now), short, SeededRng(1))

    assert plan.sends[0].send_at.astimezone(short.timezone).date() == date(2026, 3, 3)
    assert MIN_USABLE_SECONDS > 0


@pytest.mark.parametrize(
    ("invalid_request", "invalid_config"),
    [
        (request(1, datetime(2026, 3, 2, 13)), None),
        (
            request(
                2,
                datetime(2026, 3, 2, 13, tzinfo=UTC),
                recipient_ids=(RecipientId(1), RecipientId(1)),
            ),
            None,
        ),
        (
            request(
                1,
                datetime(2026, 3, 2, 13, tzinfo=UTC),
                existing_load={date(2026, 3, 2): -1},
            ),
            None,
        ),
        (request(1, datetime(2026, 3, 2, 13, tzinfo=UTC)), config(daily_cap=0)),
    ],
)
def test_scheduler_rejects_programmer_errors(
    invalid_request: PlanRequest, invalid_config: SchedulerConfig | None
) -> None:
    with pytest.raises(ProgrammerError):
        plan_sends(invalid_request, invalid_config or config(), SeededRng(1))


def test_fallback_can_return_all_recipients_as_deferred() -> None:
    sends, deferred = fallback_day(
        [RecipientId(1)],
        datetime(2026, 3, 2, 13, tzinfo=UTC),
        1,
        config(max_per_hour=0),
    )

    assert not sends
    assert deferred == [RecipientId(1)]


def test_nonexistent_dst_wall_time_uses_first_valid_instant() -> None:
    scheduler_config = config(
        window_start=time(2), window_end=time(4), sending_days=(6,)
    )
    instant = local_window_time(date(2026, 3, 8), time(2), scheduler_config)

    assert instant.astimezone(scheduler_config.timezone).time() == time(3)
