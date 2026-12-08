from dataclasses import dataclass

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import (
    AuditRepository,
    Clock,
    SuppressionRepository,
    Transactions,
)
from mailer.domain.records import SuppressionReason
from mailer.domain.tokens import TokenRejection, verify_unsubscribe_token
from mailer.domain.values import masked_email


@dataclass(frozen=True)
class UnsubscribeDeps:
    secret: bytes
    suppressions: SuppressionRepository
    audit: AuditRepository
    transactions: Transactions
    clock: Clock


@dataclass(frozen=True)
class UnsubscribePreview:
    masked_email: str
    already_unsubscribed: bool


@dataclass(frozen=True)
class UnsubscribeOutcome:
    newly_unsubscribed: bool


def preview_unsubscribe(
    token: str, deps: UnsubscribeDeps
) -> Result[UnsubscribePreview, TokenRejection]:
    subject_result = verify_unsubscribe_token(token, deps.secret)
    if isinstance(subject_result, Err):
        return subject_result
    subject = subject_result.value
    preview = UnsubscribePreview(
        masked_email(subject.email), deps.suppressions.contains(subject.email)
    )
    return Ok(preview)


def unsubscribe(
    token: str, deps: UnsubscribeDeps
) -> Result[UnsubscribeOutcome, TokenRejection]:
    subject_result = verify_unsubscribe_token(token, deps.secret)
    if isinstance(subject_result, Err):
        return subject_result
    subject = subject_result.value
    now = deps.clock.now()
    with deps.transactions.transaction():
        added = deps.suppressions.add(
            subject.email, SuppressionReason.UNSUBSCRIBED, now, subject.campaign_id
        )
        if added:
            deps.audit.append(
                now,
                "recipient",
                "unsubscribed",
                {
                    "email": masked_email(subject.email),
                    "campaign_id": str(int(subject.campaign_id)),
                },
            )
    return Ok(UnsubscribeOutcome(added))
