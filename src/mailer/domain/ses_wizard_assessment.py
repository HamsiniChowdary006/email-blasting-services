from mailer.domain.errors import Err, Ok, Result, SendError
from mailer.domain.ses_setup import (
    CREDENTIAL_ERROR_CODES,
    NOT_FOUND_CODES,
    LiveChecks,
    SesAccountSnapshot,
    SesIdentitySnapshot,
    SesWizardState,
    StepAssessment,
    StepState,
    WizardStep,
    effective_region,
    effective_subdomain,
)
from mailer.domain.user_config import UserConfig

DETAIL_KEYS = frozenset(
    {
        "region_saved",
        "region_missing",
        "subdomain_missing",
        "awaiting_credentials",
        "identity_not_found",
        "credentials_rejected",
        "check_unavailable",
        "identity_pending",
        "identity_failed",
        "identity_temporary_failure",
        "identity_not_started",
        "identity_unverified",
        "dkim_pending",
        "dkim_failed",
        "dkim_temporary_failure",
        "dkim_not_started",
        "subdomain_verified",
        "test_inbox_missing",
        "inbox_not_verified",
        "inbox_pending",
        "inbox_failed",
        "inboxes_verified",
        "production_inboxes",
        "requested_awaiting_credentials",
        "sandbox_not_requested",
        "sandbox_requested",
        "sending_disabled",
        "quota_below_cap",
        "production",
        "settings_missing",
        "credentials_missing",
        "secret_missing",
        "credentials_saved",
        "simulator_not_run",
        "simulator_partial",
        "simulator_failed",
        "simulator_passed",
    }
)


def assess_steps(
    state: SesWizardState,
    config: UserConfig | None,
    secret_stored: bool,
    checks: LiveChecks,
) -> tuple[StepAssessment, ...]:
    return (
        region_assessment(state, config),
        subdomain_assessment(state, config, checks),
        test_inboxes_assessment(state, checks),
        production_assessment(state, config, checks),
        credentials_assessment(config, secret_stored, checks),
        simulator_assessment(state),
    )


def region_assessment(
    state: SesWizardState, config: UserConfig | None
) -> StepAssessment:
    if effective_region(state, config):
        return StepAssessment(WizardStep.REGION, StepState.DONE, "region_saved")
    return StepAssessment(WizardStep.REGION, StepState.NOT_STARTED, "region_missing")


def subdomain_assessment(
    state: SesWizardState, config: UserConfig | None, checks: LiveChecks
) -> StepAssessment:
    if not effective_subdomain(state, config):
        return StepAssessment(
            WizardStep.SUBDOMAIN, StepState.NOT_STARTED, "subdomain_missing"
        )
    check = checks.subdomain
    if check is None:
        return StepAssessment(
            WizardStep.SUBDOMAIN, StepState.NOT_STARTED, "awaiting_credentials"
        )
    if isinstance(check, Err):
        return error_assessment(WizardStep.SUBDOMAIN, check.error, "identity_not_found")
    snapshot = check.value
    if not snapshot.verified_for_sending:
        detail = status_detail("identity", snapshot.verification_status)
        return StepAssessment(WizardStep.SUBDOMAIN, StepState.ATTENTION, detail)
    if snapshot.dkim_status != "SUCCESS":
        detail = status_detail("dkim", snapshot.dkim_status)
        return StepAssessment(WizardStep.SUBDOMAIN, StepState.ATTENTION, detail)
    return StepAssessment(WizardStep.SUBDOMAIN, StepState.DONE, "subdomain_verified")


def test_inboxes_assessment(
    state: SesWizardState, checks: LiveChecks
) -> StepAssessment:
    account = checks.account
    if (
        isinstance(account, Ok)
        and account.value.production_access
        and account.value.sending_enabled
    ):
        return StepAssessment(
            WizardStep.TEST_INBOXES, StepState.DONE, "production_inboxes"
        )
    if not state.test_inbox:
        return StepAssessment(
            WizardStep.TEST_INBOXES, StepState.NOT_STARTED, "test_inbox_missing"
        )
    if checks.sign_in is None or checks.test_inbox is None:
        return StepAssessment(
            WizardStep.TEST_INBOXES, StepState.NOT_STARTED, "awaiting_credentials"
        )
    for check in (checks.sign_in, checks.test_inbox):
        problem = inbox_problem(check)
        if problem is not None:
            return problem
    return StepAssessment(WizardStep.TEST_INBOXES, StepState.DONE, "inboxes_verified")


def inbox_problem(
    check: Result[SesIdentitySnapshot, SendError],
) -> StepAssessment | None:
    if isinstance(check, Err):
        return error_assessment(
            WizardStep.TEST_INBOXES, check.error, "inbox_not_verified"
        )
    if check.value.verified_for_sending:
        return None
    detail = status_detail("inbox", check.value.verification_status)
    if detail == "inbox_unverified":
        detail = "inbox_not_verified"
    return StepAssessment(WizardStep.TEST_INBOXES, StepState.ATTENTION, detail)


def production_assessment(
    state: SesWizardState, config: UserConfig | None, checks: LiveChecks
) -> StepAssessment:
    check = checks.account
    if check is None:
        detail = (
            "requested_awaiting_credentials"
            if state.production_requested_at is not None
            else "awaiting_credentials"
        )
        return StepAssessment(WizardStep.PRODUCTION, StepState.NOT_STARTED, detail)
    if isinstance(check, Err):
        return error_assessment(WizardStep.PRODUCTION, check.error, "check_unavailable")
    account = check.value
    if not account.production_access:
        detail = (
            "sandbox_requested"
            if state.production_requested_at is not None
            else "sandbox_not_requested"
        )
        return StepAssessment(WizardStep.PRODUCTION, StepState.ATTENTION, detail)
    if not account.sending_enabled:
        return StepAssessment(
            WizardStep.PRODUCTION, StepState.ATTENTION, "sending_disabled"
        )
    if quota_below_cap(account, config):
        return StepAssessment(
            WizardStep.PRODUCTION, StepState.ATTENTION, "quota_below_cap"
        )
    return StepAssessment(WizardStep.PRODUCTION, StepState.DONE, "production")


def quota_below_cap(account: SesAccountSnapshot, config: UserConfig | None) -> bool:
    if config is None or account.max_24_hour_send is None:
        return False
    return account.max_24_hour_send < config.daily_cap.value


def credentials_assessment(
    config: UserConfig | None, secret_stored: bool, checks: LiveChecks
) -> StepAssessment:
    if config is None:
        return StepAssessment(
            WizardStep.CREDENTIALS, StepState.NOT_STARTED, "settings_missing"
        )
    if config.ses_access_key_id is None:
        return StepAssessment(
            WizardStep.CREDENTIALS, StepState.NOT_STARTED, "credentials_missing"
        )
    if not secret_stored:
        return StepAssessment(
            WizardStep.CREDENTIALS, StepState.ATTENTION, "secret_missing"
        )
    check = checks.account
    if isinstance(check, Err):
        return error_assessment(
            WizardStep.CREDENTIALS, check.error, "check_unavailable"
        )
    return StepAssessment(WizardStep.CREDENTIALS, StepState.DONE, "credentials_saved")


def simulator_assessment(state: SesWizardState) -> StepAssessment:
    done = (
        state.simulator_success_at,
        state.simulator_bounce_at,
        state.simulator_complaint_at,
    )
    if all(done):
        return StepAssessment(WizardStep.SIMULATOR, StepState.DONE, "simulator_passed")
    if any(done):
        return StepAssessment(
            WizardStep.SIMULATOR, StepState.ATTENTION, "simulator_partial"
        )
    if state.simulator_error_code:
        return StepAssessment(
            WizardStep.SIMULATOR, StepState.ATTENTION, "simulator_failed"
        )
    return StepAssessment(
        WizardStep.SIMULATOR, StepState.NOT_STARTED, "simulator_not_run"
    )


def error_assessment(
    step: WizardStep, error: SendError, not_found_detail: str
) -> StepAssessment:
    if error.code in NOT_FOUND_CODES:
        return StepAssessment(step, StepState.ATTENTION, not_found_detail)
    if error.code in CREDENTIAL_ERROR_CODES:
        return StepAssessment(step, StepState.ATTENTION, "credentials_rejected")
    return StepAssessment(step, StepState.ATTENTION, "check_unavailable")


def status_detail(prefix: str, status: str) -> str:
    known = {
        "PENDING": "pending",
        "FAILED": "failed",
        "TEMPORARY_FAILURE": "temporary_failure",
        "NOT_STARTED": "not_started",
    }
    suffix = known.get(status)
    if suffix is None:
        return f"{prefix}_unverified"
    return f"{prefix}_{suffix}"
