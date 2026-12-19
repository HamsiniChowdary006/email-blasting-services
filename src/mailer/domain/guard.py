from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class GuardConfig:
    min_sample: int = 50
    bounce_rate: float = 0.05
    complaint_rate: float = 0.001
    window_days: int = 7


@dataclass(frozen=True)
class GuardCounts:
    sent: int
    bounced: int
    complained: int

    @property
    def total(self) -> int:
        return self.sent + self.bounced + self.complained


class GuardTripKind(Enum):
    BOUNCE_RATE = "bounce_rate"
    COMPLAINT_RATE = "complaint_rate"


@dataclass(frozen=True)
class GuardTrip:
    kind: GuardTripKind
    counts: GuardCounts
    rate: float
    threshold: float


def evaluate_guard(counts: GuardCounts, config: GuardConfig) -> GuardTrip | None:
    if counts.total < config.min_sample or counts.total == 0:
        return None
    complaint_rate = counts.complained / counts.total
    if complaint_rate > config.complaint_rate:
        return GuardTrip(
            GuardTripKind.COMPLAINT_RATE,
            counts,
            complaint_rate,
            config.complaint_rate,
        )
    bounce_rate = counts.bounced / counts.total
    if bounce_rate > config.bounce_rate:
        return GuardTrip(
            GuardTripKind.BOUNCE_RATE, counts, bounce_rate, config.bounce_rate
        )
    return None
