from mailer.application.campaigns_types import CampaignDeps
from mailer.domain.screening import (
    ScreeningRequest,
    ScreeningViolation,
    screen_message,
)
from mailer.domain.values import CampaignId


def screening_violations(
    deps: CampaignDeps, subject: str, body: str
) -> tuple[ScreeningViolation, ...]:
    request = ScreeningRequest(deps.screening_identity, subject, body)
    return screen_message(request)


def flag_impersonation(
    deps: CampaignDeps,
    violations: tuple[ScreeningViolation, ...],
    stage: str,
    campaign_id: CampaignId | None = None,
) -> None:
    organizations = sorted(
        {violation.organization for violation in violations if violation.organization}
    )
    detail = {
        "stage": stage,
        "organization": ", ".join(organizations),
        "fields": ", ".join(
            sorted({violation.field.value for violation in violations})
        ),
        "kinds": ", ".join(sorted({violation.kind.value for violation in violations})),
    }
    if campaign_id is not None:
        detail["campaign_id"] = str(int(campaign_id))
    with deps.transactions.transaction():
        deps.audit.append(deps.clock.now(), "client", "impersonation_blocked", detail)
