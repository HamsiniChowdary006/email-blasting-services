from dataclasses import dataclass, replace

from mailer.application.sending import SendingDeps, send_transactional
from mailer.application.ses_wizard_simulator import (
    mark_simulator_done,
    simulator_body,
    simulator_done,
)
from mailer.application.user_config import UserConfigService
from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import (
    AuditRepository,
    Clock,
    LicenseStatus,
    SesSetup,
    SesWizardRepository,
    Transactions,
)
from mailer.domain.ses_setup import (
    SIMULATOR_DOMAIN,
    DnsRecord,
    LiveChecks,
    SesAccountSnapshot,
    SesIdentitySnapshot,
    SesWizardState,
    SimulatorKind,
    StepAssessment,
    dmarc_domain,
    dns_records,
    effective_region,
    effective_subdomain,
    iam_policy_text,
    production_use_case_text,
    valid_sending_subdomain,
)
from mailer.domain.ses_wizard_assessment import assess_steps
from mailer.domain.transactional import (
    TransactionalRequest,
    build_transactional_message,
)
from mailer.domain.user_config import (
    ConfigErrorKind,
    ConfigFieldError,
    UserConfig,
    draft_from_config,
    parsed_region,
)
from mailer.domain.values import EmailAddress, ProviderMessageId, email_address

FIRST_STEP = 1
LAST_STEP = 6
NOT_APPROVED = SendError(
    ErrorClass.CONFIGURATION,
    "VerificationNotApproved",
    "Sending stays locked until your account verification is approved. "
    "Finish verification first, then run this test.",
)
NOT_CONFIGURED = SendError(
    ErrorClass.CONFIGURATION,
    "SesNotConfigured",
    "Sending settings are not saved yet. Open Settings and save them.",
)


@dataclass(frozen=True)
class SesWizardDeps:
    repository: SesWizardRepository
    setup: SesSetup
    user_config: UserConfigService
    sending: SendingDeps
    audit: AuditRepository
    transactions: Transactions
    clock: Clock


@dataclass(frozen=True)
class SesWizardView:
    state: SesWizardState
    config: UserConfig | None
    sign_in_email: EmailAddress
    region: str
    subdomain: str
    checks: LiveChecks
    assessments: tuple[StepAssessment, ...]
    dns_records: tuple[DnsRecord, ...]
    production_text: str
    iam_policy: str
    secret_stored: bool
    is_fake: bool
    production_unlocked: bool = False

    @property
    def account(self) -> Result[SesAccountSnapshot, SendError] | None:
        return self.checks.account


class SesWizardService:
    def __init__(self, deps: SesWizardDeps) -> None:
        self._deps = deps

    def view(self, sign_in_email: EmailAddress) -> SesWizardView:
        state = self._deps.repository.get()
        config = self._deps.user_config.current()
        subdomain = effective_subdomain(state, config)
        checks = self.live_checks(state, config, sign_in_email, subdomain)
        snapshot = subdomain_snapshot(checks)
        configured_domain = config.business_domain.value if config else subdomain
        business_domain = dmarc_domain(subdomain, configured_domain)
        return SesWizardView(
            state=state,
            config=config,
            sign_in_email=sign_in_email,
            region=effective_region(state, config),
            subdomain=subdomain,
            checks=checks,
            assessments=assess_steps(
                state, config, self._deps.user_config.secret_stored(), checks
            ),
            dns_records=(
                dns_records(subdomain, business_domain, snapshot) if subdomain else ()
            ),
            production_text=(
                production_use_case_text(config) if config is not None else ""
            ),
            iam_policy=iam_policy_text(
                effective_region(state, config) or "us-east-1",
                subdomain or "send.example.com",
                inbox_identities(state, sign_in_email),
            ),
            secret_stored=self._deps.user_config.secret_stored(),
            is_fake=checks_are_fake(checks),
            production_unlocked=self.production_unlocked(config),
        )

    def current_step(self) -> int:
        return self._deps.repository.get().current_step

    def live_checks(
        self,
        state: SesWizardState,
        config: UserConfig | None,
        sign_in_email: EmailAddress,
        subdomain: str,
    ) -> LiveChecks:
        if config is None or not self.checks_can_run(config):
            return LiveChecks()
        setup = self._deps.setup
        return LiveChecks(
            subdomain=(setup.setup_identity_status(subdomain) if subdomain else None),
            sign_in=setup.setup_identity_status(sign_in_email.value),
            test_inbox=(
                setup.setup_identity_status(state.test_inbox)
                if state.test_inbox
                else None
            ),
            account=setup.setup_account_status(),
        )

    def checks_can_run(self, config: UserConfig) -> bool:
        if self._deps.setup.is_fake:
            return True
        return (
            config.ses_access_key_id is not None
            and self._deps.user_config.secret_stored()
        )

    def save_region(
        self, raw_region: str
    ) -> Result[None, tuple[ConfigFieldError, ...]]:
        errors: list[ConfigFieldError] = []
        region = parsed_region(raw_region, errors)
        if region is None:
            return Err(tuple(errors))
        config = self._deps.user_config.current()
        if config is not None and config.ses_region != region:
            draft = replace(draft_from_config(config), ses_region=region.value)
            saved = self._deps.user_config.save(draft, "", False)
            if isinstance(saved, Err):
                return saved
        state = self._deps.repository.get()
        self.persist(
            replace(state, region=region.value, current_step=2),
            "ses_wizard_region_saved",
            {"region": region.value},
        )
        return Ok(None)

    def save_subdomain(
        self, raw_subdomain: str
    ) -> Result[None, tuple[ConfigFieldError, ...]]:
        config = self._deps.user_config.current()
        candidate = raw_subdomain.strip().lower()
        if not valid_sending_subdomain(candidate, config):
            return Err(
                (
                    ConfigFieldError(
                        "sending_subdomain", ConfigErrorKind.DOMAIN_MISMATCH
                    ),
                )
            )
        state = self._deps.repository.get()
        self.persist(
            replace(state, sending_subdomain=candidate, current_step=3),
            "ses_wizard_subdomain_saved",
            {"subdomain": candidate},
        )
        return Ok(None)

    def save_test_inbox(
        self, raw_inbox: str
    ) -> Result[None, tuple[ConfigFieldError, ...]]:
        parsed = email_address(raw_inbox)
        if isinstance(parsed, Err) or parsed.value.value.endswith(
            "@" + SIMULATOR_DOMAIN
        ):
            return Err(
                (ConfigFieldError("test_inbox", ConfigErrorKind.INVALID_FORMAT),)
            )
        state = self._deps.repository.get()
        self.persist(
            replace(state, test_inbox=parsed.value.value, current_step=4),
            "ses_wizard_test_inbox_saved",
            {},
        )
        return Ok(None)

    def production_unlocked(self, config: UserConfig | None) -> bool:
        provider = self._deps.sending.runtime.license_provider
        if provider.status() is LicenseStatus.SUSPENDED:
            return False
        if config is None:
            return True
        return provider.allows_sending_from(config.business_domain.value)

    def save_production(
        self, website_url: str, requested: bool
    ) -> Result[None, tuple[ConfigFieldError, ...]]:
        if not self.production_unlocked(self._deps.user_config.current()):
            return Err((ConfigFieldError("production", ConfigErrorKind.REQUIRED),))
        candidate = website_url.strip()
        if candidate and not valid_website_url(candidate):
            return Err(
                (ConfigFieldError("website_url", ConfigErrorKind.INVALID_FORMAT),)
            )
        state = self._deps.repository.get()
        requested_at = state.production_requested_at
        if requested and requested_at is None:
            requested_at = self._deps.clock.now()
        if not requested:
            requested_at = None
        self.persist(
            replace(
                state,
                website_url=candidate,
                production_requested_at=requested_at,
                current_step=5,
            ),
            "ses_wizard_production_saved",
            {"requested": "yes" if requested else "no"},
        )
        return Ok(None)

    def save_credentials(
        self, access_key_id: str, secret_text: str
    ) -> Result[None, tuple[ConfigFieldError, ...]]:
        config = self._deps.user_config.current()
        if config is None:
            return Err((ConfigFieldError("settings", ConfigErrorKind.REQUIRED),))
        if not access_key_id.strip():
            return Err(
                (ConfigFieldError("ses_access_key_id", ConfigErrorKind.REQUIRED),)
            )
        if not secret_text.strip() and not self._deps.user_config.secret_stored():
            return Err((ConfigFieldError("ses_secret", ConfigErrorKind.REQUIRED),))
        state = self._deps.repository.get()
        draft = replace(
            draft_from_config(config),
            ses_region=state.region or config.ses_region.value,
            ses_access_key_id=access_key_id.strip(),
        )
        saved = self._deps.user_config.save(draft, secret_text, False)
        if isinstance(saved, Err):
            return saved
        self.persist(
            replace(state, current_step=6),
            "ses_wizard_credentials_saved",
            {},
        )
        return Ok(None)

    def run_simulator(self) -> Result[None, SendError]:
        config = self._deps.user_config.current()
        state = self._deps.repository.get()
        if config is None:
            self.record_simulator_error(state, NOT_CONFIGURED)
            return Err(NOT_CONFIGURED)
        provider = self._deps.sending.runtime.license_provider
        if provider.status() is LicenseStatus.SUSPENDED or not (
            provider.allows_sending_from(config.business_domain.value)
        ):
            self.record_simulator_error(state, NOT_APPROVED)
            return Err(NOT_APPROVED)
        for kind in SimulatorKind:
            if simulator_done(state, kind):
                continue
            result = self.send_simulator_kind(config, kind)
            if isinstance(result, Err):
                self.record_simulator_error(state, result.error)
                return result
            state = mark_simulator_done(state, kind, self._deps.clock.now())
            self.persist(state, "ses_wizard_simulator_sent", {"kind": kind.value})
        if state.simulator_error_code:
            state = replace(state, simulator_error_code="")
            self.persist(state, "ses_wizard_simulator_passed", {})
        return Ok(None)

    def send_simulator_kind(
        self, config: UserConfig, kind: SimulatorKind
    ) -> Result[ProviderMessageId, SendError]:
        recipient = email_address(kind.address)
        assert isinstance(recipient, Ok)
        built = build_transactional_message(
            TransactionalRequest(
                to=recipient.value,
                from_address=config.from_address,
                reply_to=config.reply_to_address,
                subject=f"SES setup test ({kind.value})",
                text_body=simulator_body(config, kind),
                from_name=config.from_name,
            )
        )
        assert isinstance(built, Ok)
        return send_transactional(self._deps.sending, built.value)

    def record_simulator_error(self, state: SesWizardState, error: SendError) -> None:
        detail = f"{error.code}: {error.message}"[:400]
        self.persist(
            replace(state, simulator_error_code=detail),
            "ses_wizard_simulator_failed",
            {"code": error.code, "message": error.message[:400]},
        )

    def goto_step(self, step: int) -> None:
        state = self._deps.repository.get()
        clamped = max(FIRST_STEP, min(LAST_STEP, step))
        self.persist(
            replace(state, current_step=clamped),
            "ses_wizard_step_opened",
            {"step": str(clamped)},
        )

    def persist(
        self, state: SesWizardState, action: str, detail: dict[str, str]
    ) -> None:
        now = self._deps.clock.now()
        with self._deps.transactions.transaction():
            self._deps.repository.save(state, now)
            self._deps.audit.append(now, "client", action, detail)


def subdomain_snapshot(checks: LiveChecks) -> SesIdentitySnapshot | None:
    check = checks.subdomain
    return check.value if isinstance(check, Ok) else None


def checks_are_fake(checks: LiveChecks) -> bool:
    account = checks.account
    if isinstance(account, Ok) and account.value.is_fake:
        return True
    snapshot = subdomain_snapshot(checks)
    return snapshot is not None and snapshot.is_fake


def inbox_identities(
    state: SesWizardState, sign_in_email: EmailAddress
) -> tuple[str, ...]:
    identities = [sign_in_email.value]
    if state.test_inbox and state.test_inbox not in identities:
        identities.append(state.test_inbox)
    return tuple(identities)


def valid_website_url(value: str) -> bool:
    for prefix in ("https://", "http://"):
        if value.startswith(prefix):
            host = value[len(prefix) :].split("/")[0]
            return "." in host and " " not in value
    return False
