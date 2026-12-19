from datetime import datetime, timedelta

from mailer.application.sending_types import (
    CLAIM_COUNT_END_NUDGE,
    SendingDeps,
)
from mailer.domain.guard import GuardCounts, GuardTrip, evaluate_guard
from mailer.domain.states import RecipientStatus

GUARD_AUDIT_SCAN_LIMIT = 200


def trip_guard_if_needed(deps: SendingDeps, now: datetime) -> bool:
    if deps.runtime.app_state.get().paused_by_guard:
        return True
    trip = guard_trip(deps, now)
    if trip is None:
        return False
    with deps.stores.transactions.transaction():
        deps.runtime.app_state.set_paused_by_guard(True)
        deps.stores.audit.append(
            now,
            "worker",
            "sending_auto_paused_guard",
            {
                "reason": trip.kind.value,
                "sent": str(trip.counts.sent),
                "bounced": str(trip.counts.bounced),
                "complained": str(trip.counts.complained),
                "rate_percent": f"{trip.rate * 100:.2f}",
                "threshold_percent": f"{trip.threshold * 100:.2f}",
            },
        )
    return True


def guard_trip(deps: SendingDeps, now: datetime) -> GuardTrip | None:
    config = deps.pacing.guard
    start = max(
        now - timedelta(days=config.window_days),
        last_resume_at(deps) or now - timedelta(days=config.window_days),
    )
    outcomes = deps.stores.recipients.outcome_counts_between(
        start, now + CLAIM_COUNT_END_NUDGE
    )
    counts = GuardCounts(
        sent=outcomes.get(RecipientStatus.SENT, 0),
        bounced=outcomes.get(RecipientStatus.BOUNCED, 0),
        complained=outcomes.get(RecipientStatus.COMPLAINED, 0),
    )
    return evaluate_guard(counts, config)


def last_resume_at(deps: SendingDeps) -> datetime | None:
    for entry in deps.stores.audit.recent(GUARD_AUDIT_SCAN_LIMIT):
        if entry.action == "sending_resumed":
            return entry.at
    return None
