from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pytest
from tests.fakes.sending import SendingEnv, delivery_subject

from mailer.application.sending import startup_recovery, tick
from mailer.application.sending_schedule import local_day_bounds
from mailer.domain.records import CampaignStatus, LicenseStatus, Recipient
from mailer.domain.rendering import RenderedMessage
from mailer.domain.scheduler import effective_cap
from mailer.domain.states import RecipientStatus
from mailer.domain.tokens import TokenSubject
from mailer.domain.values import CampaignId
from mailer.infra.mail.fake_gateway import FakeGatewayCrash

CLAIMED_STATUSES = frozenset(
    {
        RecipientStatus.SENDING,
        RecipientStatus.SENT,
        RecipientStatus.NEEDS_REVIEW,
        RecipientStatus.BOUNCED,
        RecipientStatus.COMPLAINED,
    }
)


@dataclass(frozen=True)
class Delivery:
    email: str
    campaign_id: int
    step: int
    at: datetime


class SendingMachineHelpers:
    env: SendingEnv
    campaign_ids: list[CampaignId]
    step: int
    deliveries: list[Delivery]
    recorded_deliveries: int
    suppression_steps: dict[str, int]
    resend_allowances: Counter[tuple[str, int]]
    queued_outcomes: int

    def crash_can_be_attempted(self) -> bool:
        state = self.env.app_state.get()
        blocked = (
            state.paused
            or state.paused_by_guard
            or state.license_status is LicenseStatus.SUSPENDED
        )
        return (
            self.queued_outcomes == 0
            and not blocked
            and bool(self.scheduled_recipients())
        )

    def advance_to_next_due(self) -> bool:
        scheduled = self.scheduled_recipients()
        target = min(row.send_at for row in scheduled if row.send_at is not None)
        if target > self.env.clock.now():
            self.env.clock.value = target
        return self.claimable_due_exists()

    def scheduled_recipients(self) -> tuple[Recipient, ...]:
        rows: list[Recipient] = []
        for campaign_id in self.campaign_ids:
            campaign = self.env.campaigns.get(campaign_id)
            if campaign is None or campaign.status is not CampaignStatus.SCHEDULED:
                continue
            rows.extend(
                row
                for row in self.env.recipients.list_for_campaign(campaign_id)
                if row.status is RecipientStatus.SCHEDULED and row.send_at is not None
            )
        return tuple(rows)

    def begin_step(self) -> None:
        self.step += 1

    def crash_and_recover(self) -> None:
        with pytest.raises(FakeGatewayCrash):
            tick(self.env.deps)
        self.queued_outcomes = 0
        startup_recovery(self.env.deps)

    def record_new_deliveries(self) -> None:
        sent = self.env.gateway.sent_messages
        for message in sent[self.recorded_deliveries :]:
            assert isinstance(message, RenderedMessage)
            subject = delivery_subject(message)
            assert isinstance(subject, TokenSubject)
            self.deliveries.append(
                Delivery(
                    subject.email.value,
                    int(subject.campaign_id),
                    self.step,
                    self.env.clock.now(),
                )
            )
        self.recorded_deliveries = len(sent)

    def assert_no_unapproved_duplicate_deliveries(self) -> None:
        counts = Counter(
            (delivery.email, delivery.campaign_id) for delivery in self.deliveries
        )
        for key, count in counts.items():
            assert count <= 1 + self.resend_allowances[key]

    def assert_no_delivery_to_suppressed_address(self) -> None:
        for delivery in self.deliveries:
            suppressed_step = self.suppression_steps.get(delivery.email)
            assert suppressed_step is None or suppressed_step > delivery.step

    def assert_daily_claims_within_cap(self) -> None:
        config = self.env.deps.pacing.scheduler_config
        first_send_day = self.env.app_state.get().first_send_day
        counts: Counter[date] = Counter()
        for row in self.all_recipients():
            if row.status in CLAIMED_STATUSES and row.claimed_at is not None:
                counts[row.claimed_at.astimezone(config.timezone).date()] += 1
        for day, count in counts.items():
            cap = effective_cap(day, first_send_day or day, config)
            assert count <= cap

    def all_recipients(self) -> tuple[Recipient, ...]:
        return tuple(
            row
            for campaign_id in self.campaign_ids
            for row in self.env.recipients.list_for_campaign(campaign_id)
        )

    def needs_review_recipients(self) -> tuple[Recipient, ...]:
        return tuple(
            row
            for row in self.all_recipients()
            if row.status is RecipientStatus.NEEDS_REVIEW
        )

    def scheduled_load(self) -> dict[date, int]:
        config = self.env.deps.pacing.scheduler_config
        load: dict[date, int] = {}
        for row in self.all_recipients():
            if row.status is RecipientStatus.SCHEDULED and row.send_at is not None:
                day = row.send_at.astimezone(config.timezone).date()
                load[day] = load.get(day, 0) + 1
        return load

    def claimable_due_exists(self) -> bool:
        if self.sending_blocked():
            return False
        now = self.env.clock.now()
        config = self.env.deps.pacing.scheduler_config
        today = now.astimezone(config.timezone).date()
        day_start, day_end = local_day_bounds(config, today)
        if not self.caps_allow_claim(now, day_start, day_end):
            return False
        candidates = self.due_candidates(day_end)
        grace = timedelta(minutes=self.env.deps.pacing.lateness_grace_minutes)
        overdue = any(
            row.send_at is not None and row.send_at < now - grace for row in candidates
        )
        return not overdue and self.has_due_unsuppressed(candidates, now)

    def sending_blocked(self) -> bool:
        state = self.env.app_state.get()
        return (
            self.queued_outcomes > 0
            or state.paused
            or state.paused_by_guard
            or state.license_status is LicenseStatus.SUSPENDED
        )

    def has_due_unsuppressed(
        self, candidates: tuple[Recipient, ...], now: datetime
    ) -> bool:
        return any(
            row.send_at is not None
            and row.send_at <= now
            and not self.env.suppressions.contains(row.email)
            for row in candidates
        )

    def caps_allow_claim(
        self, now: datetime, day_start: datetime, day_end: datetime
    ) -> bool:
        config = self.env.deps.pacing.scheduler_config
        state = self.env.app_state.get()
        today = now.astimezone(config.timezone).date()
        cap = effective_cap(today, state.first_send_day or today, config)
        daily = self.env.recipients.count_claimed_between(day_start, day_end)
        hourly = self.env.recipients.count_claimed_between(
            now - timedelta(hours=1), now + timedelta(seconds=1)
        )
        return daily < cap and hourly < config.max_per_hour

    def due_candidates(self, day_end: datetime) -> tuple[Recipient, ...]:
        rows: list[Recipient] = []
        for campaign_id in self.campaign_ids:
            campaign = self.env.campaigns.get(campaign_id)
            if campaign is None or campaign.status is not CampaignStatus.SCHEDULED:
                continue
            rows.extend(
                row
                for row in self.env.recipients.list_for_campaign(campaign_id)
                if row.status is RecipientStatus.SCHEDULED
                and row.send_at is not None
                and row.send_at < day_end
            )
        return tuple(rows)
