from datetime import UTC, datetime

from tests.fakes.repositories import (
    FakeAuditRepository,
    FakeSuppressionRepository,
    FakeTransactions,
)
from tests.fakes.system import FakeClock

from mailer.application.unsubscribing import (
    UnsubscribeDeps,
    UnsubscribeOutcome,
    UnsubscribePreview,
    preview_unsubscribe,
    unsubscribe,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.records import SuppressionReason
from mailer.domain.tokens import TokenRejection, make_unsubscribe_token
from mailer.domain.values import CampaignId, EmailAddress

SECRET = b"test-secret-key-with-at-least-32-characters"
EMAIL = EmailAddress("jane@example.com")
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


def make_deps(
    suppressions: FakeSuppressionRepository | None = None,
    audit: FakeAuditRepository | None = None,
) -> UnsubscribeDeps:
    return UnsubscribeDeps(
        SECRET,
        suppressions or FakeSuppressionRepository(),
        audit or FakeAuditRepository(),
        FakeTransactions(),
        FakeClock(NOW),
    )


def test_preview_shows_masked_email_without_mutating() -> None:
    suppressions = FakeSuppressionRepository()
    token = make_unsubscribe_token(EMAIL, CampaignId(3), SECRET)

    result = preview_unsubscribe(token, make_deps(suppressions))

    assert result == Ok(UnsubscribePreview("j***@example.com", False))
    assert suppressions.contains(EMAIL) is False


def test_preview_reports_already_unsubscribed() -> None:
    suppressions = FakeSuppressionRepository()
    suppressions.add(EMAIL, SuppressionReason.UNSUBSCRIBED, NOW, None)
    token = make_unsubscribe_token(EMAIL, CampaignId(3), SECRET)

    result = preview_unsubscribe(token, make_deps(suppressions))

    assert result == Ok(UnsubscribePreview("j***@example.com", True))


def test_unsubscribe_suppresses_address_with_source_campaign() -> None:
    suppressions = FakeSuppressionRepository()
    audit = FakeAuditRepository()
    token = make_unsubscribe_token(EMAIL, CampaignId(3), SECRET)

    result = unsubscribe(token, make_deps(suppressions, audit))

    assert result == Ok(UnsubscribeOutcome(True))
    assert suppressions.contains(EMAIL) is True
    found = suppressions.search("jane", 10, 0)
    assert found[0].reason is SuppressionReason.UNSUBSCRIBED
    assert found[0].source_campaign_id == CampaignId(3)
    entries = audit.recent(5)
    assert len(entries) == 1
    assert entries[0].action == "unsubscribed"
    assert entries[0].detail["email"] == "j***@example.com"


def test_unsubscribe_is_idempotent() -> None:
    suppressions = FakeSuppressionRepository()
    audit = FakeAuditRepository()
    deps = make_deps(suppressions, audit)
    token = make_unsubscribe_token(EMAIL, CampaignId(3), SECRET)

    first = unsubscribe(token, deps)
    second = unsubscribe(token, deps)

    assert first == Ok(UnsubscribeOutcome(True))
    assert second == Ok(UnsubscribeOutcome(False))
    assert suppressions.count() == 1
    assert len(audit.recent(5)) == 1


def test_unsubscribe_rejects_tampered_token_without_mutating() -> None:
    suppressions = FakeSuppressionRepository()
    token = make_unsubscribe_token(EMAIL, CampaignId(3), SECRET)
    payload, tag = token.split(".")
    tampered = f"{payload}.{'A' if tag[0] != 'A' else 'B'}{tag[1:]}"

    result = unsubscribe(tampered, make_deps(suppressions))

    assert result == Err(TokenRejection.BAD_SIGNATURE)
    assert suppressions.contains(EMAIL) is False
