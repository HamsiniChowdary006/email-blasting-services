from mailer.application.campaigns_types import (
    CampaignDeps,
    CampaignFailure,
    CampaignFailureKind,
)
from mailer.domain.ports import LicenseStatus
from mailer.domain.records import Campaign
from mailer.domain.screening import (
    ScreeningRequest,
    ScreeningViolation,
    screen_message,
    screen_template_text,
)
from mailer.domain.user_config import identity_violations, screening_identity
from mailer.domain.values import CampaignId


def screening_violations(
    deps: CampaignDeps, subject: str, body: str
) -> tuple[ScreeningViolation, ...]:
    config = deps.user_config.current()
    if config is None:
        return screen_template_text(subject, body, "")
    request = ScreeningRequest(screening_identity(config), subject, body)
    identity = tuple(violation for _field, violation in identity_violations(config))
    return tuple(dict.fromkeys(identity + screen_message(request)))


def queue_preflight_failure(
    deps: CampaignDeps, campaign: Campaign
) -> CampaignFailure | None:
    config = deps.user_config.current()
    if config is None:
        return CampaignFailure(CampaignFailureKind.NOT_CONFIGURED)
    provider = deps.sending_deps.runtime.license_provider
    if provider.status() is LicenseStatus.SUSPENDED or not (
        provider.allows_sending_from(config.business_domain.value)
    ):
        return CampaignFailure(CampaignFailureKind.NOT_APPROVED)
    violations = screening_violations(
        deps, campaign.subject_snapshot, campaign.body_snapshot
    )
    if not violations:
        return None
    flag_impersonation(deps, violations, "campaign_queue", campaign.id)
    return CampaignFailure(
        CampaignFailureKind.IMPERSONATION_BLOCKED, screening=violations
    )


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
