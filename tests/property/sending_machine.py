import tempfile
from collections import Counter
from datetime import timedelta
from pathlib import Path

from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from tests.fakes.messages import address
from tests.fakes.rng import SeededRng
from tests.fakes.sending import (
    SendingEnvOptions,
    emails,
    make_sending_env,
    scheduler_config,
)
from tests.property.sending_machine_helpers import Delivery, SendingMachineHelpers

from mailer.application.sending import tick
from mailer.application.sending_schedule import unplaced_assignments
from mailer.domain.errors import ErrorClass, SendError
from mailer.domain.records import (
    CampaignStatus,
    LicenseStatus,
    ListType,
    NewCampaign,
    NewRecipient,
    SuppressionReason,
)
from mailer.domain.schedule_types import PlanRequest
from mailer.domain.scheduler import plan_sends
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId

EMAIL_POOL = emails(12)
MAX_CAMPAIGNS = 4


FAILURE_CODES = {
    ErrorClass.TRANSIENT: "Throttling",
    ErrorClass.PERMANENT: "MessageRejected",
    ErrorClass.CONFIGURATION: "SendingPausedException",
}


class SendingMachine(SendingMachineHelpers, RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.env = make_sending_env(
            Path(self._tmpdir.name),
            SendingEnvOptions(
                config=scheduler_config(
                    daily_cap=8,
                    max_per_hour=4,
                    ramp_enabled=True,
                    ramp_caps=(3, 5, 8),
                ),
                rng=SeededRng(1234),
                tick_limit=3,
                retry_attempts=2,
                retry_backoff_minutes=(2, 10),
            ),
        )
        self.campaign_ids: list[CampaignId] = []
        self.step = 0
        self.deliveries: list[Delivery] = []
        self.recorded_deliveries = 0
        self.suppression_steps: dict[str, int] = {}
        self.resend_allowances: Counter[tuple[str, int]] = Counter()
        self.queued_outcomes = 0

    def teardown(self) -> None:
        self.env.database.close()
        self._tmpdir.cleanup()

    @initialize()
    def start_with_campaign_and_worker(self) -> None:
        self.begin_step()
        self.create_campaign_now(seed=1, count=4)
        for _ in range(240):
            self.env.clock.value += timedelta(minutes=1)
            self.tick_step()

    @precondition(lambda self: len(self.campaign_ids) < MAX_CAMPAIGNS)
    @rule(seed=st.integers(min_value=0, max_value=10000), count=st.integers(1, 5))
    def create_campaign(self, seed: int, count: int) -> None:
        self.begin_step()
        self.create_campaign_now(seed, count)

    def create_campaign_now(self, seed: int, count: int) -> None:
        chosen = tuple(
            EMAIL_POOL[(seed + offset) % len(EMAIL_POOL)] for offset in range(count)
        )
        campaign_id = self.env.campaigns.create(
            NewCampaign(
                f"Campaign {len(self.campaign_ids)}",
                "list.csv",
                "Hello {{first_name}}",
                "Hi {{first_name}}, your update is ready.",
                self.env.clock.now(),
            )
        )
        self.env.recipients.add_many(
            campaign_id,
            tuple(
                NewRecipient(address(email), ListType.COLD, f"User{index}")
                for index, email in enumerate(chosen)
            ),
        )
        rows = self.env.recipients.list_for_campaign(campaign_id)
        config = self.env.deps.pacing.scheduler_config
        state = self.env.app_state.get()
        plan = plan_sends(
            PlanRequest(
                tuple(row.id for row in rows),
                self.scheduled_load(),
                state.first_send_day,
                self.env.clock.now(),
            ),
            config,
            SeededRng(seed),
        )
        assignments = tuple(
            (send.recipient_id, send.send_at) for send in plan.sends
        ) + unplaced_assignments(plan.unplaced, config, self.env.clock.now().date())
        self.env.recipients.schedule(assignments)
        if plan.first_send_day is not None:
            self.env.app_state.set_first_send_day(plan.first_send_day)
        self.env.campaigns.set_status(campaign_id, CampaignStatus.SCHEDULED)
        self.campaign_ids.append(campaign_id)

    @rule()
    def tick(self) -> None:
        self.begin_step()
        self.tick_step()

    @rule(minutes=st.sampled_from([30, 60, 180, 360]))
    def run_worker(self, minutes: int) -> None:
        self.begin_step()
        for _ in range(minutes):
            self.env.clock.value += timedelta(minutes=1)
            self.tick_step()

    @rule()
    def run_worker_for_an_hour(self) -> None:
        self.begin_step()
        for _ in range(60):
            self.env.clock.value += timedelta(minutes=1)
            self.tick_step()

    def tick_step(self) -> None:
        sends_before = len(self.env.gateway.messages)
        tick(self.env.deps)
        sends = len(self.env.gateway.messages) - sends_before
        self.queued_outcomes = max(0, self.queued_outcomes - sends)

    @rule(minutes=st.sampled_from([1, 5, 15, 45, 180, 720, 1440]))
    def advance_clock(self, minutes: int) -> None:
        self.begin_step()
        self.env.clock.value += timedelta(minutes=minutes)

    @rule(kind=st.sampled_from(list(FAILURE_CODES)))
    def program_failure(self, kind: ErrorClass) -> None:
        self.begin_step()
        self.env.gateway.fail_next(SendError(kind, FAILURE_CODES[kind], "programmed"))
        self.queued_outcomes += 1

    @precondition(lambda self: self.crash_can_be_attempted())
    @rule()
    def crash_before_delivery(self) -> None:
        self.begin_step()
        if self.advance_to_next_due():
            self.env.gateway.crash_next()
            self.crash_and_recover()

    @precondition(lambda self: self.crash_can_be_attempted())
    @rule()
    def crash_after_delivery(self) -> None:
        self.begin_step()
        if self.advance_to_next_due():
            self.env.gateway.crash_after_delivery_next()
            self.crash_and_recover()

    @rule(index=st.integers(min_value=0, max_value=len(EMAIL_POOL) - 1))
    def unsubscribe(self, index: int) -> None:
        self.begin_step()
        email = EMAIL_POOL[index]
        added = self.env.suppressions.add(
            address(email), SuppressionReason.UNSUBSCRIBED, self.env.clock.now(), None
        )
        if added:
            self.suppression_steps[email] = self.step

    @rule()
    def toggle_pause(self) -> None:
        self.begin_step()
        self.env.app_state.set_paused(not self.env.app_state.get().paused)

    @rule()
    def toggle_guard(self) -> None:
        self.begin_step()
        state = self.env.app_state.get()
        self.env.app_state.set_paused_by_guard(not state.paused_by_guard)

    @rule()
    def toggle_license(self) -> None:
        self.begin_step()
        state = self.env.app_state.get()
        next_status = (
            LicenseStatus.ACTIVE
            if state.license_status is LicenseStatus.SUSPENDED
            else LicenseStatus.SUSPENDED
        )
        self.env.app_state.set_license(next_status, "stateful", self.env.clock.now())

    @precondition(lambda self: bool(self.needs_review_recipients()))
    @rule(pick=st.integers(min_value=0, max_value=1000), again=st.booleans())
    def resolve_needs_review(self, pick: int, again: bool) -> None:
        self.begin_step()
        rows = self.needs_review_recipients()
        row = rows[pick % len(rows)]
        now = self.env.clock.now()
        if again:
            resolved = self.env.recipients.resolve_needs_review(
                row.id, RecipientStatus.SCHEDULED, now, now
            )
            self.resend_allowances[(row.email.value, int(row.campaign_id))] += 1
        else:
            resolved = self.env.recipients.resolve_needs_review(
                row.id, RecipientStatus.SENT, now
            )
        assert resolved

    @invariant()
    def sending_invariants_hold(self) -> None:
        self.record_new_deliveries()
        self.assert_no_unapproved_duplicate_deliveries()
        self.assert_no_delivery_to_suppressed_address()
        self.assert_daily_claims_within_cap()
        assert all(
            row.status is not RecipientStatus.SENDING for row in self.all_recipients()
        )
