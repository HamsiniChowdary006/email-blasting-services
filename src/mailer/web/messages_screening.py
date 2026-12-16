from mailer.domain.screening import (
    ScreeningField,
    ScreeningViolation,
    ViolationKind,
)

IMPERSONATION_HEADING = "This campaign was not scheduled"
FIELD_LABELS = {
    ScreeningField.DISPLAY_NAME: "sender name",
    ScreeningField.SENDER_ADDRESS: "sender address",
    ScreeningField.SUBJECT: "subject",
    ScreeningField.BODY: "message",
}


def impersonation_text(violations: tuple[ScreeningViolation, ...]) -> str:
    organizations = sorted(
        {violation.organization for violation in violations if violation.organization}
    )
    fields = sorted({FIELD_LABELS[violation.field] for violation in violations})
    parts = []
    if organizations:
        parts.append(
            f"This looks like it impersonates {', '.join(organizations)} "
            f"in the {', '.join(fields)}. Only an account whose verified "
            "sending domain belongs to that organization can use its name, "
            "so it was blocked and this attempt was recorded. Remove the "
            "name and try again, or contact support if this is your own "
            "organization."
        )
    if any(
        violation.kind is ViolationKind.SENDER_DOMAIN_MISMATCH
        for violation in violations
    ):
        parts.append(
            "The sender address does not belong to your verified sending "
            "domain. Use an address on that domain and try again."
        )
    return " ".join(parts)


def template_screening_error(
    violations: tuple[ScreeningViolation, ...],
) -> str:
    return "Your message was not saved. " + impersonation_text(violations)


def campaign_screening_error(
    violations: tuple[ScreeningViolation, ...],
) -> str:
    return "Nothing was queued or sent. " + impersonation_text(violations)
