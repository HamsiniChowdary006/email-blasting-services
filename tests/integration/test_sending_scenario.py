from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fakes.sending import (
    SendingEnvOptions,
    add_scheduled_campaign,
    campaign_recipients,
    delivery_subject,
    emails,
    make_sending_env,
    scheduler_config,
)

from mailer.application.sending import startup_recovery, tick
from mailer.domain.records import SuppressionReason
from mailer.domain.rendering import RenderedMessage
from mailer.domain.states import RecipientStatus
from mailer.domain.tokens import TokenSubject
from mailer.domain.values import EmailAddress
from mailer.infra.mail.fake_gateway import FakeGatewayCrash


def test_sending_scenario_actually_delivers_mail(tmp_path: Path) -> None:
    env = make_sending_env(
        tmp_path,
        SendingEnvOptions(
            config=scheduler_config(daily_cap=8, max_per_hour=4),
            tick_limit=3,
        ),
    )
    start = datetime(2026, 3, 2, 8, tzinfo=UTC)
    campaign_id = add_scheduled_campaign(env, emails(3), start)
    try:
        env.gateway.crash_after_delivery_next()
        with pytest.raises(FakeGatewayCrash):
            tick(env.deps)
        startup_recovery(env.deps)
        rows = campaign_recipients(env, campaign_id)
        review = next(row for row in rows if row.status is RecipientStatus.NEEDS_REVIEW)
        env.recipients.resolve_needs_review(review.id, RecipientStatus.SENT, start)
        for row in rows[1:]:
            env.recipients.resolve_needs_review(
                row.id, RecipientStatus.SCHEDULED, start, start
            )
        env.suppressions.add(
            rows[1].email, SuppressionReason.UNSUBSCRIBED, start, campaign_id
        )
        env.clock.value = start + timedelta(minutes=10)
        tick(env.deps)
        final_rows = campaign_recipients(env, campaign_id)
        deliveries = tuple(
            subject
            for message in env.gateway.sent_messages
            if isinstance(message, RenderedMessage)
            for subject in [delivery_subject(message)]
            if isinstance(subject, TokenSubject)
        )
    finally:
        env.database.close()

    expected_deliveries = 2
    assert len(deliveries) == expected_deliveries
    keys = {(subject.email.value, int(subject.campaign_id)) for subject in deliveries}
    assert len(keys) == len(deliveries)
    assert all(subject.email != final_rows[1].email for subject in deliveries)
    assert {row.status for row in final_rows} == {
        RecipientStatus.SENT,
        RecipientStatus.SUPPRESSED,
    }
    assert isinstance(final_rows[0].email, EmailAddress)
