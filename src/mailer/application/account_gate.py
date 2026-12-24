from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from mailer.application.account_state import (
    StoredAccount,
    gate_state_for,
    stored_from_grant,
    stored_from_secret_values,
    stored_secret_values,
)
from mailer.domain.account import (
    ALL_ACCOUNT_SECRET_NAMES,
    REJECTED_STATUSES,
    WAITING_STATUSES,
    AccountGrant,
    AccountProfile,
    AccountServiceError,
    AccountServiceErrorKind,
    AccountStatus,
    DocumentUpload,
    GateKind,
    GateState,
    LicenseGrant,
    SignupDetails,
    account_id_required_error,
    domain_matches_license,
    not_signed_in_error,
)
from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import (
    AccountService,
    AuditRepository,
    Clock,
    LicenseStatus,
    LicenseTokenVerifier,
    SecretStore,
)
from mailer.domain.user_config import SecretValue

REFRESH_INTERVAL = timedelta(minutes=15)


@dataclass(frozen=True)
class AccountGateDeps:
    service: AccountService | None
    secret_store: SecretStore
    clock: Clock
    verifier: LicenseTokenVerifier
    audit: AuditRepository | None = None
    required: bool = False


class AccountGateService:
    def __init__(self, deps: AccountGateDeps) -> None:
        self._deps = deps
        self._last_refresh_attempt: datetime | None = None
        self._last_audited_kind: GateKind | None = None

    @property
    def enabled(self) -> bool:
        return self._deps.service is not None

    def snapshot(self) -> StoredAccount | None:
        values = {}
        for name in ALL_ACCOUNT_SECRET_NAMES:
            raw = self._deps.secret_store.get(name)
            if raw is not None:
                values[name] = raw.value
        return stored_from_secret_values(values)

    def has_stored_account(self) -> bool:
        return any(
            self._deps.secret_store.get(name) is not None
            for name in ALL_ACCOUNT_SECRET_NAMES
        )

    def profile(self) -> AccountProfile | None:
        stored = self.snapshot()
        return stored.profile if stored is not None else None

    def state(self) -> GateState:
        if not self.enabled:
            if self._deps.required:
                return GateState(
                    GateKind.INVALID, detail="account_service_not_configured"
                )
            return GateState(GateKind.DISABLED)
        if not self.has_stored_account():
            return GateState(GateKind.NOT_SIGNED_IN)
        stored = self.snapshot()
        if stored is None:
            return GateState(GateKind.INVALID, detail="stored_state_unreadable")
        return gate_state_for(stored, self._deps.verifier, self._deps.clock.now())

    def status(self) -> LicenseStatus:
        if not self.enabled:
            if self._deps.required:
                return LicenseStatus.SUSPENDED
            return LicenseStatus.ACTIVE
        self.refresh_if_needed()
        if self.state().can_send:
            return LicenseStatus.ACTIVE
        return LicenseStatus.SUSPENDED

    def allows_sending_from(self, domain: str) -> bool:
        if not self.enabled:
            return not self._deps.required
        state = self.state()
        if not state.can_send or state.profile is None:
            return False
        return domain_matches_license(domain, state.profile.sending_domain)

    def signup(self, details: SignupDetails) -> Result[GateState, AccountServiceError]:
        service = self.require_service()
        if isinstance(service, Err):
            return service
        result = service.value.signup(details)
        if isinstance(result, Err):
            return result
        self.store_grant(result.value)
        self.audit("account_signed_up", {})
        return Ok(self.state())

    def request_login_code(self, email: str) -> Result[None, AccountServiceError]:
        service = self.require_service()
        if isinstance(service, Err):
            return service
        result = service.value.request_login_code(email.strip().lower())
        if isinstance(result, Err):
            return result
        stored = self.snapshot() or StoredAccount()
        self.save(replace(stored, pending_email=email.strip().lower()))
        return Ok(None)

    def verify_code(self, code: str) -> Result[GateState, AccountServiceError]:
        service = self.require_service()
        if isinstance(service, Err):
            return service
        stored = self.snapshot()
        result = self.verify_pending_code(service.value, stored, code.strip())
        if isinstance(result, Err):
            return result
        self.store_grant(result.value)
        self.audit("account_email_verified", {})
        return Ok(self.advance_verification())

    def verify_pending_code(
        self,
        service: AccountService,
        stored: StoredAccount | None,
        code: str,
    ) -> Result[AccountGrant, AccountServiceError]:
        if stored is not None and stored.pending_email:
            return service.verify_login_code(stored.pending_email, code)
        if stored is not None and stored.pending_account_id > 0:
            return service.verify_email_code(stored.pending_account_id, code)
        return Err(
            account_id_required_error(
                "Start by creating an account or requesting a login code."
            )
        )

    def check_verification(self) -> Result[GateState, AccountServiceError]:
        service = self.require_service()
        if isinstance(service, Err):
            return service
        stored = self.snapshot()
        if stored is None or stored.profile is None:
            return Ok(self.state())
        fetched = service.value.fetch_account(
            stored.profile.account_id, stored.account_token
        )
        if isinstance(fetched, Err):
            return fetched
        self.save(replace(stored, profile=fetched.value, last_detail=""))
        return Ok(self.advance_verification())

    def advance_verification(self) -> GateState:
        stored = self.snapshot()
        if stored is None or stored.profile is None:
            return self.state()
        profile = stored.profile
        if profile.status is AccountStatus.APPROVED:
            return self.refresh(force=True)
        if profile.status in REJECTED_STATUSES:
            return self.state()
        if profile.domain_verified and profile.status in WAITING_STATUSES:
            return self.state()
        if not profile.email_verified:
            return self.state()
        return self.verify_domain_then_evaluate(stored)

    def verify_domain_then_evaluate(self, stored: StoredAccount) -> GateState:
        service = self._deps.service
        profile = stored.profile
        if service is None or profile is None:
            return self.state()
        if not profile.domain_verified:
            checked = service.verify_domain(profile.account_id, stored.account_token)
            if isinstance(checked, Err):
                self.save(replace(stored, last_detail=checked.error.code))
                return self.state()
            self.store_grant(checked.value)
            stored = self.snapshot() or stored
            profile = stored.profile or profile
            if profile.status is AccountStatus.APPROVED:
                return self.refresh(force=True)
        return self.evaluate(stored)

    def evaluate(self, stored: StoredAccount) -> GateState:
        service = self._deps.service
        profile = stored.profile
        if service is None or profile is None:
            return self.state()
        if profile.status is not AccountStatus.PENDING_EMAIL:
            return self.state()
        result = service.evaluate(profile.account_id, stored.account_token)
        if isinstance(result, Err):
            self.save(replace(stored, last_detail=result.error.code))
            return self.state()
        self.store_grant(result.value)
        if result.value.profile.status is AccountStatus.APPROVED:
            return self.refresh(force=True)
        return self.state()

    def upload_document(
        self, upload: DocumentUpload
    ) -> Result[None, AccountServiceError]:
        service = self.require_service()
        if isinstance(service, Err):
            return service
        stored = self.snapshot()
        if stored is None or stored.profile is None:
            return Err(not_signed_in_error())
        return service.value.upload_document(
            stored.profile.account_id, stored.account_token, upload
        )

    def refresh_if_needed(self) -> None:
        if not self.enabled or self.snapshot() is None:
            return
        now = self._deps.clock.now()
        last = self._last_refresh_attempt
        if last is not None and now - last < REFRESH_INTERVAL:
            return
        self.refresh()

    def refresh(self, force: bool = False) -> GateState:
        service = self._deps.service
        stored = self.snapshot()
        if service is None or stored is None or stored.profile is None:
            return self.state()
        self._last_refresh_attempt = self._deps.clock.now()
        fetched = service.fetch_account(stored.profile.account_id, stored.account_token)
        if isinstance(fetched, Err):
            return self.refresh_failed(stored, fetched.error)
        stored = replace(stored, profile=fetched.value)
        if fetched.value.status is not AccountStatus.APPROVED:
            return self.block_for_status(stored)
        return self.activate(stored)

    def refresh_failed(
        self, stored: StoredAccount, error: AccountServiceError
    ) -> GateState:
        detail = (
            "unreachable"
            if error.kind is AccountServiceErrorKind.UNREACHABLE
            else error.code
        )
        self.save(replace(stored, last_detail=detail))
        return self.state()

    def block_for_status(self, stored: StoredAccount) -> GateState:
        profile = stored.profile
        blocked = replace(
            stored,
            license_token="",
            blocked_reason="",
            last_detail=profile.status.value if profile is not None else "",
        )
        self.save(blocked)
        state = self.state()
        self.audit_gate_transition(state)
        return state

    def activate(self, stored: StoredAccount) -> GateState:
        service = self._deps.service
        profile = stored.profile
        if service is None or profile is None:
            return self.state()
        key_result = service.public_key()
        if isinstance(key_result, Err):
            return self.refresh_failed(stored, key_result.error)
        if stored.public_key and stored.public_key != key_result.value:
            self.save(replace(stored, last_detail="license_key_changed"))
            self.audit("license_key_change_refused", {})
            state = self.state()
            return replace(state, detail="license_key_changed")
        grant_result = self.license_grant(stored)
        if isinstance(grant_result, Err):
            return self.license_failed(stored, grant_result.error)
        candidate = replace(
            stored,
            license_token=grant_result.value.token,
            public_key=key_result.value,
            blocked_reason="",
            last_detail="",
        )
        state = gate_state_for(candidate, self._deps.verifier, self._deps.clock.now())
        if state.kind is GateKind.ACTIVE:
            self.save(candidate)
            self.audit_gate_transition(state)
            return state
        self.save(replace(candidate, license_token="", last_detail=state.detail))
        return self.state()

    def license_grant(
        self, stored: StoredAccount
    ) -> Result[LicenseGrant, AccountServiceError]:
        service = self._deps.service
        profile = stored.profile
        if service is None or profile is None:
            return Err(not_signed_in_error())
        if stored.license_token and self.token_still_valid(stored):
            refreshed = service.refresh_license(
                profile.account_id, stored.account_token, stored.license_token
            )
            if isinstance(refreshed, Ok):
                return refreshed
            if refreshed.error.code == "license_revoked":
                return refreshed
        return service.issue_license(profile.account_id, stored.account_token)

    def token_still_valid(self, stored: StoredAccount) -> bool:
        if not stored.public_key:
            return False
        checked = self._deps.verifier.verify(
            stored.public_key, stored.license_token, self._deps.clock.now()
        )
        return isinstance(checked, Ok)

    def license_failed(
        self, stored: StoredAccount, error: AccountServiceError
    ) -> GateState:
        if error.code == "license_revoked":
            self.save(
                replace(
                    stored,
                    license_token="",
                    blocked_reason="license_revoked",
                    last_detail="license_revoked",
                )
            )
            state = self.state()
            self.audit_gate_transition(state)
            return state
        return self.refresh_failed(stored, error)

    def sign_out_account(self) -> None:
        for name in ALL_ACCOUNT_SECRET_NAMES:
            self._deps.secret_store.delete(name)
        self._last_refresh_attempt = None
        self.audit("account_signed_out", {})

    def require_service(self) -> Result[AccountService, AccountServiceError]:
        if self._deps.service is None:
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.VALIDATION,
                    "account_service_not_configured",
                    "The account service is not configured in this app.",
                )
            )
        return Ok(self._deps.service)

    def store_grant(self, grant: AccountGrant) -> None:
        previous = self.snapshot() or StoredAccount()
        self.save(stored_from_grant(previous, grant))

    def save(self, stored: StoredAccount) -> None:
        values = stored_secret_values(stored)
        for name in ALL_ACCOUNT_SECRET_NAMES:
            value = values.get(name)
            if value is None:
                self._deps.secret_store.delete(name)
            else:
                self._deps.secret_store.set(name, SecretValue(value))

    def audit(self, action: str, detail: dict[str, str]) -> None:
        if self._deps.audit is not None:
            self._deps.audit.append(self._deps.clock.now(), "account", action, detail)

    def audit_gate_transition(self, state: GateState) -> None:
        if state.kind is self._last_audited_kind:
            return
        self._last_audited_kind = state.kind
        action = "license_activated" if state.can_send else "license_sending_blocked"
        self.audit(action, {"state": state.kind.value, "detail": state.detail})
