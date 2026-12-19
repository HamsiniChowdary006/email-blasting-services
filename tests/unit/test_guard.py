from mailer.domain.guard import (
    GuardConfig,
    GuardCounts,
    GuardTripKind,
    evaluate_guard,
)

CONFIG = GuardConfig()


def test_below_min_sample_never_trips() -> None:
    assert evaluate_guard(GuardCounts(sent=1, bounced=1, complained=0), CONFIG) is None
    assert evaluate_guard(GuardCounts(sent=40, bounced=9, complained=0), CONFIG) is None


def test_bounce_rate_at_threshold_does_not_trip() -> None:
    counts = GuardCounts(sent=95, bounced=5, complained=0)

    assert evaluate_guard(counts, CONFIG) is None


def test_bounce_rate_above_threshold_trips() -> None:
    counts = GuardCounts(sent=94, bounced=6, complained=0)

    trip = evaluate_guard(counts, CONFIG)

    assert trip is not None
    assert trip.kind is GuardTripKind.BOUNCE_RATE
    assert trip.counts == counts


def test_single_complaint_after_min_sample_trips() -> None:
    counts = GuardCounts(sent=49, bounced=0, complained=1)

    trip = evaluate_guard(counts, CONFIG)

    assert trip is not None
    assert trip.kind is GuardTripKind.COMPLAINT_RATE


def test_complaint_rate_at_threshold_does_not_trip() -> None:
    counts = GuardCounts(sent=999, bounced=0, complained=1)

    assert evaluate_guard(counts, CONFIG) is None


def test_clean_outcomes_do_not_trip() -> None:
    counts = GuardCounts(sent=300, bounced=2, complained=0)

    assert evaluate_guard(counts, CONFIG) is None
