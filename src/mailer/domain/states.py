from enum import Enum

from mailer.domain.errors import IllegalTransition


class RecipientStatus(Enum):
    PENDING = "pending"
    SCHEDULED = "scheduled"
    SENDING = "sending"
    SENT = "sent"
    SUPPRESSED = "suppressed"
    CANCELLED = "cancelled"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    BOUNCED = "bounced"
    COMPLAINED = "complained"


TRANSITIONS = frozenset(
    {
        (RecipientStatus.PENDING, RecipientStatus.SCHEDULED),
        (RecipientStatus.PENDING, RecipientStatus.CANCELLED),
        (RecipientStatus.SCHEDULED, RecipientStatus.SENDING),
        (RecipientStatus.SCHEDULED, RecipientStatus.SUPPRESSED),
        (RecipientStatus.SCHEDULED, RecipientStatus.CANCELLED),
        (RecipientStatus.SENDING, RecipientStatus.SENT),
        (RecipientStatus.SENDING, RecipientStatus.SCHEDULED),
        (RecipientStatus.SENDING, RecipientStatus.FAILED),
        (RecipientStatus.SENDING, RecipientStatus.NEEDS_REVIEW),
        (RecipientStatus.NEEDS_REVIEW, RecipientStatus.SENT),
        (RecipientStatus.NEEDS_REVIEW, RecipientStatus.SCHEDULED),
        (RecipientStatus.SENT, RecipientStatus.BOUNCED),
        (RecipientStatus.SENT, RecipientStatus.COMPLAINED),
    }
)


def transition(current: RecipientStatus, target: RecipientStatus) -> RecipientStatus:
    if (current, target) not in TRANSITIONS:
        raise IllegalTransition(
            f"Cannot transition from {current.value} to {target.value}."
        )
    return target
