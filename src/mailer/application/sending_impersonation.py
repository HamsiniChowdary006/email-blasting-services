from collections.abc import Callable
from datetime import datetime

from mailer.application.sending_types import SendingDeps
from mailer.domain.records import (
    AttemptOutcome,
    AttemptResult,
    ClaimedRecipient,
)
from mailer.domain.rendering import RenderedMessage
from mailer.domain.screening import (
    ScreeningRequest,
    ScreeningViolation,
    screen_message,
)
from mailer.domain.states import RecipientStatus
from mailer.domain.user_config import (
    UserConfig,
    identity_violations,
    screening_identity,
)


def rendered_violations(
    message: RenderedMessage, user_config: UserConfig
) -> tuple[ScreeningViolation, ...]:
    identity = tuple(
        violation for _field, violation in identity_violations(user_config)
    )
    request = ScreeningRequest(
        screening_identity(user_config), message.subject, message.text_body
    )
    return tuple(dict.fromkeys(identity + screen_message(request)))


def pause_for_impersonation(
    deps: SendingDeps,
    claimed: ClaimedRecipient,
    now: datetime,
    violations: tuple[ScreeningViolation, ...],
    finish: Callable[[AttemptResult], None],
) -> None:
    organizations = sorted(
        {violation.organization for violation in violations if violation.organization}
    )
    with deps.stores.transactions.transaction():
        finish(
            AttemptResult(
                claimed.attempt_id,
                AttemptOutcome.CONFIGURATION_ERROR,
                now,
                RecipientStatus.SCHEDULED,
                "impersonation_blocked",
                None,
                claimed.recipient.send_at,
            )
        )
        deps.runtime.app_state.set_paused(True)
        deps.stores.audit.append(
            now,
            "worker",
            "impersonation_blocked",
            {
                "stage": "worker_send",
                "organization": ", ".join(organizations),
                "fields": ", ".join(
                    sorted({violation.field.value for violation in violations})
                ),
                "campaign_id": str(int(claimed.recipient.campaign_id)),
            },
        )
