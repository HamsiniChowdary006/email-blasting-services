from datetime import date, datetime

from mailer.application import sending_impersonation as impersonation
from mailer.application.sending_completion import complete_campaigns
from mailer.application.sending_guard import trip_guard_if_needed
from mailer.application.sending_schedule import (
    local_day_bounds,
    retry_send_at,
)
from mailer.application.sending_schedule import (
    replan_overdue as replan_overdue,
)
from mailer.application.sending_types import (
    CLAIM_COUNT_END_NUDGE,
    HOURLY_WINDOW,
    IDLE_DAILY_CAP,
    IDLE_HOURLY_CAP,
    IDLE_LICENSE_DOMAIN_MISMATCH,
    IDLE_LICENSE_SUSPENDED,
    IDLE_NOT_CONFIGURED,
    IDLE_PAUSED,
    IDLE_PAUSED_BY_GUARD,
    TickCounts,
)
from mailer.application.sending_types import (
    SendingDeps as SendingDeps,
)
from mailer.application.sending_types import (
    SendingMessageConfig as SendingMessageConfig,
)
from mailer.application.sending_types import (
    SendingPacingConfig as SendingPacingConfig,
)
from mailer.application.sending_types import (
    SendingRuntime as SendingRuntime,
)
from mailer.application.sending_types import (
    SendingStores as SendingStores,
)
from mailer.application.sending_types import (
    TickReport as TickReport,
)
from mailer.domain.errors import Err, ErrorClass, Ok, ProgrammerError, Result, SendError
from mailer.domain.records import (
    AppState,
    AttemptOutcome,
    AttemptResult,
    Campaign,
    ClaimedRecipient,
    ClaimOutcome,
    ClaimRequest,
    LicenseStatus,
    NewRecipient,
    Recipient,
)
from mailer.domain.rendering import (
    RenderedMessage,
    RenderFailure,
    RenderRequest,
    render_message,
)
from mailer.domain.scheduler import effective_cap
from mailer.domain.states import RecipientStatus
from mailer.domain.tokens import make_unsubscribe_token, unsubscribe_url
from mailer.domain.transactional import TransactionalMessage
from mailer.domain.user_config import (
    UserConfig,
    scheduler_config_with_cap,
    sender_identity,
)
from mailer.domain.values import ProviderMessageId


def startup_recovery(deps: SendingDeps) -> int:
    now = deps.runtime.clock.now()
    with deps.stores.transactions.transaction():
        count = deps.stores.recipients.mark_stale_sending_for_review(now)
        if count > 0:
            deps.stores.audit.append(
                now,
                "worker",
                "startup_recovery_needs_review",
                {"count": str(count)},
            )
    return count


def tick(deps: SendingDeps) -> TickReport:
    now = deps.runtime.clock.now()
    state = deps.runtime.app_state.get()
    reason = idle_reason(deps, state)
    if reason is not None:
        return TickReport(idle_reason=reason)
    user_config = deps.user_config.current()
    if user_config is None:
        return TickReport(idle_reason=IDLE_NOT_CONFIGURED)
    if not deps.runtime.license_provider.allows_sending_from(
        user_config.business_domain.value
    ):
        return TickReport(idle_reason=IDLE_LICENSE_DOMAIN_MISMATCH)
    if trip_guard_if_needed(deps, now):
        return TickReport(idle_reason=IDLE_PAUSED_BY_GUARD)
    first_send_day = ensure_first_send_day(deps, state, now)
    replanned = replan_overdue(deps)
    config = scheduler_config_with_cap(deps.pacing.scheduler_config, user_config)
    today = now.astimezone(config.timezone).date()
    day_start, day_end = local_day_bounds(config, today)
    cap = effective_cap(today, first_send_day, config)
    limit = hourly_limit(deps, now)
    if limit <= 0:
        return TickReport(replanned=replanned, idle_reason=IDLE_HOURLY_CAP)
    outcome = deps.stores.recipients.claim_due(
        ClaimRequest(now, limit, day_start, day_end, cap)
    )
    counts = process_claimed(deps, outcome, now, user_config)
    complete_campaigns(deps)
    guard_tripped = trip_guard_if_needed(deps, now)
    return TickReport(
        claimed=len(outcome.claimed),
        sent=counts.sent,
        retried=counts.retried,
        failed=counts.failed,
        suppressed=len(outcome.suppressed),
        replanned=replanned,
        released=counts.released,
        idle_reason=counts.stopped_reason
        or (IDLE_PAUSED_BY_GUARD if guard_tripped else None)
        or daily_cap_reason(deps, outcome, day_start, day_end, cap),
    )


def send_transactional(
    deps: SendingDeps, message: TransactionalMessage
) -> Result[ProviderMessageId, SendError]:
    gateway = deps.runtime.gateway
    return gateway.send(message)


def idle_reason(deps: SendingDeps, state: AppState) -> str | None:
    if deps.runtime.license_provider.status() is LicenseStatus.SUSPENDED:
        return IDLE_LICENSE_SUSPENDED
    if state.paused:
        return IDLE_PAUSED
    if state.paused_by_guard:
        return IDLE_PAUSED_BY_GUARD
    return None


def ensure_first_send_day(deps: SendingDeps, state: AppState, now: datetime) -> date:
    if state.first_send_day is not None:
        return state.first_send_day
    today = now.astimezone(deps.pacing.scheduler_config.timezone).date()
    deps.runtime.app_state.set_first_send_day(today)
    return today


def hourly_limit(deps: SendingDeps, now: datetime) -> int:
    claimed = deps.stores.recipients.count_claimed_between(
        now - HOURLY_WINDOW, now + CLAIM_COUNT_END_NUDGE
    )
    remaining = deps.pacing.scheduler_config.max_per_hour - claimed
    return min(deps.pacing.tick_limit, remaining)


def daily_cap_reason(
    deps: SendingDeps,
    outcome: ClaimOutcome,
    day_start: datetime,
    day_end: datetime,
    cap: int,
) -> str | None:
    if outcome.claimed or outcome.suppressed:
        return None
    claimed = deps.stores.recipients.count_claimed_between(day_start, day_end)
    return IDLE_DAILY_CAP if claimed >= cap else None


def process_claimed(
    deps: SendingDeps,
    outcome: ClaimOutcome,
    now: datetime,
    user_config: UserConfig,
) -> TickCounts:
    counts = TickCounts()
    stopped = False
    for claimed in outcome.claimed:
        if not stopped and deps.runtime.license_provider.status() is (
            LicenseStatus.SUSPENDED
        ):
            counts.configuration_code = IDLE_LICENSE_SUSPENDED
            counts.stopped_reason = IDLE_LICENSE_SUSPENDED
            stopped = True
        if stopped:
            release_claim(deps, claimed, now, counts)
            continue
        stopped = process_one(deps, claimed, now, counts, user_config)
    return counts


def process_one(
    deps: SendingDeps,
    claimed: ClaimedRecipient,
    now: datetime,
    counts: TickCounts,
    user_config: UserConfig,
) -> bool:
    recipient = claimed.recipient
    rendered = render_for(deps, recipient, user_config)
    if isinstance(rendered, Err):
        record(
            deps,
            failed_result(
                claimed,
                AttemptOutcome.PERMANENT_ERROR,
                now,
                rendered.error.kind.value,
            ),
        )
        counts.failed += 1
        return False
    violations = impersonation.rendered_violations(rendered.value, user_config)
    if violations:
        impersonation.pause_for_impersonation(
            deps, claimed, now, violations, lambda result: record(deps, result)
        )
        counts.configuration_code = "impersonation_blocked"
        counts.stopped_reason = "impersonation_blocked"
        counts.released += 1
        return True
    gateway = deps.runtime.gateway
    result = gateway.send(rendered.value)
    if isinstance(result, Ok):
        record(deps, sent_result(claimed, now, result.value))
        counts.sent += 1
        return False
    return record_send_error(deps, claimed, now, counts, result.error)


def record_send_error(
    deps: SendingDeps,
    claimed: ClaimedRecipient,
    now: datetime,
    counts: TickCounts,
    error: SendError,
) -> bool:
    if error.kind is ErrorClass.TRANSIENT:
        record_transient(deps, claimed, now, counts, error)
        return False
    if error.kind is ErrorClass.PERMANENT:
        record(
            deps,
            failed_result(claimed, AttemptOutcome.PERMANENT_ERROR, now, error.code),
        )
        counts.failed += 1
        return False
    pause_for_configuration(deps, claimed, now, error)
    counts.configuration_code = error.code
    return True


def record_transient(
    deps: SendingDeps,
    claimed: ClaimedRecipient,
    now: datetime,
    counts: TickCounts,
    error: SendError,
) -> None:
    recipient = claimed.recipient
    if recipient.attempt_count < deps.pacing.retry_attempts:
        next_at = retry_send_at(deps, now, recipient.attempt_count)
        record(
            deps,
            scheduled_result(
                claimed, AttemptOutcome.TRANSIENT_ERROR, now, error.code, next_at
            ),
        )
        counts.retried += 1
        return
    record(
        deps,
        failed_result(claimed, AttemptOutcome.TRANSIENT_ERROR, now, error.code),
    )
    counts.failed += 1


def pause_for_configuration(
    deps: SendingDeps, claimed: ClaimedRecipient, now: datetime, error: SendError
) -> None:
    with deps.stores.transactions.transaction():
        record(
            deps,
            scheduled_result(
                claimed,
                AttemptOutcome.CONFIGURATION_ERROR,
                now,
                error.code,
                claimed.recipient.send_at,
            ),
        )
        deps.runtime.app_state.set_paused(True)
        deps.stores.audit.append(
            now,
            "worker",
            "sending_paused_configuration",
            {"code": error.code},
        )


def release_claim(
    deps: SendingDeps, claimed: ClaimedRecipient, now: datetime, counts: TickCounts
) -> None:
    record(
        deps,
        scheduled_result(
            claimed,
            AttemptOutcome.CONFIGURATION_ERROR,
            now,
            counts.configuration_code,
            claimed.recipient.send_at,
        ),
    )
    counts.released += 1


def record(deps: SendingDeps, result: AttemptResult) -> None:
    deps.stores.recipients.finish_attempt(result)


def failed_result(
    claimed: ClaimedRecipient,
    outcome: AttemptOutcome,
    now: datetime,
    error_code: str | None,
) -> AttemptResult:
    return AttemptResult(
        claimed.attempt_id, outcome, now, RecipientStatus.FAILED, error_code
    )


def sent_result(
    claimed: ClaimedRecipient, now: datetime, provider_id: ProviderMessageId
) -> AttemptResult:
    return AttemptResult(
        claimed.attempt_id,
        AttemptOutcome.SENT,
        now,
        RecipientStatus.SENT,
        None,
        provider_id,
    )


def scheduled_result(
    claimed: ClaimedRecipient,
    outcome: AttemptOutcome,
    now: datetime,
    error_code: str | None,
    next_send_at: datetime | None,
) -> AttemptResult:
    return AttemptResult(
        claimed.attempt_id,
        outcome,
        now,
        RecipientStatus.SCHEDULED,
        error_code,
        None,
        next_send_at,
    )


def render_for(
    deps: SendingDeps, recipient: Recipient, user_config: UserConfig
) -> Result[RenderedMessage, RenderFailure]:
    campaign = campaign_for(deps, recipient)
    token = make_unsubscribe_token(
        recipient.email, recipient.campaign_id, deps.message.unsubscribe_secret
    )
    request = RenderRequest(
        campaign.subject_snapshot,
        campaign.body_snapshot,
        NewRecipient(
            recipient.email,
            recipient.list_type,
            recipient.first_name,
            recipient.last_name,
            recipient.company,
        ),
        sender_identity(user_config),
        unsubscribe_url(deps.message.public_base_url, token),
    )
    return render_message(request)


def campaign_for(deps: SendingDeps, recipient: Recipient) -> Campaign:
    campaign = deps.stores.campaigns.get(recipient.campaign_id)
    if campaign is None:
        raise ProgrammerError("Claimed recipient campaign is missing.")
    return campaign
