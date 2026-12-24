import base64
import hashlib
import hmac
from datetime import datetime, timedelta

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.values import email_address, valid_domain
from service.application.types import (
    Evaluation,
    Failure,
    FailureKind,
    ServiceDeps,
    SignupGrant,
    SignupRequest,
)
from service.domain.identity import person_half_satisfied
from service.domain.records import (
    Account,
    AccountId,
    AccountStatus,
    AuditRecord,
    NewAccount,
    OtpChallenge,
    RiskOutcome,
    Signals,
)
from service.domain.risk import assess
from service.domain.screening import is_disposable_email, screen_business_name

TOKEN_BYTES = 32
PROOF_PREFIX = "claims-mailer-verify="


def failure(kind: FailureKind, code: str, message: str) -> Err[Failure]:
    return Err(Failure(kind, code, message))


def signup(deps: ServiceDeps, request: SignupRequest) -> Result[SignupGrant, Failure]:
    config = deps.config
    if not deps.rate_limiter.allow(
        f"signup:{request.ip}", config.signup_ip_limit, config.signup_window_seconds
    ):
        return failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many signups.")
    invalid = validate_signup(deps, request)
    if invalid is not None:
        return invalid
    now = deps.clock.now()
    token = encode_token(deps.secrets.token_bytes(TOKEN_BYTES))
    proof = encode_token(deps.secrets.token_bytes(TOKEN_BYTES))
    account_id = deps.accounts.create(new_account(request, proof, token), now)
    account = must_get(deps, account_id)
    audit(deps, account, "account", "signup", "status=pending_email")
    delivered = send_otp(deps, account, now)
    if isinstance(delivered, Err):
        return delivered
    grant = SignupGrant(
        account, token, txt_name(account), txt_value(account), delivered.value
    )
    return Ok(grant)


def validate_signup(deps: ServiceDeps, request: SignupRequest) -> Err[Failure] | None:
    fields = (
        request.name,
        request.business_name,
        request.business_email,
        request.sending_domain,
        request.intended_use,
    )
    if any(not value.strip() for value in fields):
        return failure(FailureKind.VALIDATION, "missing_field", "All fields required.")
    if isinstance(email_address(request.business_email), Err):
        return failure(FailureKind.VALIDATION, "bad_email", "Invalid business email.")
    if not valid_domain(request.sending_domain.strip().lower()):
        return failure(FailureKind.VALIDATION, "bad_domain", "Invalid sending domain.")
    email = request.business_email.strip().lower()
    existing = deps.accounts.get_by_email(email)
    if existing is not None:
        if existing.status is AccountStatus.PERMANENTLY_BANNED:
            audit(deps, existing, "system", "signup_blocked_banned_email", "refused")
        return failure(FailureKind.CONFLICT, "email_taken", "Email already registered.")
    return None


def new_account(request: SignupRequest, proof: str, token: str) -> NewAccount:
    return NewAccount(
        request.name.strip(),
        request.business_name.strip(),
        request.business_email.strip().lower(),
        request.sending_domain.strip().lower(),
        request.intended_use.strip(),
        proof,
        token_hash(token),
    )


def request_login_otp(
    deps: ServiceDeps, email: str, ip: str
) -> Result[str | None, Failure]:
    config = deps.config
    if not deps.rate_limiter.allow(
        f"otp-request:{ip}", config.signup_ip_limit, config.signup_window_seconds
    ):
        return failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many requests.")
    account = deps.accounts.get_by_email(email.strip().lower())
    if account is None:
        return Ok(None)
    return send_otp(deps, account, deps.clock.now())


def send_otp(
    deps: ServiceDeps, account: Account, now: datetime
) -> Result[str | None, Failure]:
    code = deps.secrets.numeric_code(deps.config.otp_digits)
    expiry = now + timedelta(minutes=deps.config.otp_expiry_minutes)
    deps.otps.create(
        OtpChallenge(account.id, otp_hash(deps, account.id, code), 0, now, expiry)
    )
    result = deps.mailer.deliver_otp(account.business_email, code)
    if isinstance(result, Err):
        audit(deps, account, "account", "otp_delivery_failed", result.error.code)
        return failure(
            FailureKind.DELIVERY_FAILED, "otp_delivery_failed", "Code not delivered."
        )
    audit(deps, account, "account", "otp_sent", "channel=email")
    return Ok(deps.mailer.dev_code(code))


def verify_email_otp(
    deps: ServiceDeps, account_id: AccountId, code: str, ip: str
) -> Result[SignupGrant, Failure]:
    limited = otp_verify_rate_limited(deps, ip)
    if limited is not None:
        return limited
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    return verify_account_otp(deps, account, code)


def verify_login_otp(
    deps: ServiceDeps, email: str, code: str, ip: str
) -> Result[SignupGrant, Failure]:
    limited = otp_verify_rate_limited(deps, ip)
    if limited is not None:
        return limited
    account = deps.accounts.get_by_email(email.strip().lower())
    if account is None:
        return failure(FailureKind.INVALID_CODE, "invalid_code", "Incorrect code.")
    return verify_account_otp(deps, account, code)


def otp_verify_rate_limited(deps: ServiceDeps, ip: str) -> Err[Failure] | None:
    config = deps.config
    if deps.rate_limiter.allow(
        f"otp-verify:{ip}",
        config.otp_verify_ip_limit,
        config.otp_verify_window_seconds,
    ):
        return None
    return failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many attempts.")


def verify_account_otp(
    deps: ServiceDeps, account: Account, code: str
) -> Result[SignupGrant, Failure]:
    checked = check_otp(deps, account, code)
    if isinstance(checked, Err):
        return checked
    now = deps.clock.now()
    token = encode_token(deps.secrets.token_bytes(TOKEN_BYTES))
    deps.accounts.set_email_verified(account.id, now)
    deps.accounts.set_account_token_hash(account.id, token_hash(token), now)
    updated = must_get(deps, account.id)
    audit(deps, updated, "account", "email_verified", "channel=email_otp")
    return Ok(SignupGrant(updated, token, txt_name(updated), txt_value(updated)))


def check_otp(deps: ServiceDeps, account: Account, code: str) -> Result[None, Failure]:
    now = deps.clock.now()
    challenge = deps.otps.latest(account.id)
    if challenge is None or challenge.consumed_at is not None:
        return failure(FailureKind.INVALID_CODE, "no_challenge", "Request a new code.")
    if challenge.expires_at is not None and now >= challenge.expires_at:
        deps.otps.consume(account.id, now)
        return failure(FailureKind.EXPIRED_CODE, "code_expired", "Code expired.")
    candidate = otp_hash(deps, account.id, code.strip())
    if not hmac.compare_digest(candidate, challenge.code_hash):
        return record_wrong_code(deps, account, challenge.attempts + 1, now)
    deps.otps.consume(account.id, now)
    return Ok(None)


def record_wrong_code(
    deps: ServiceDeps, account: Account, attempts: int, now: datetime
) -> Result[None, Failure]:
    deps.otps.record_attempt(account.id, attempts)
    if attempts >= deps.config.otp_max_attempts:
        deps.otps.consume(account.id, now)
        audit(deps, account, "account", "otp_locked", f"attempts={attempts}")
    return failure(FailureKind.INVALID_CODE, "invalid_code", "Incorrect code.")


def verify_domain(
    deps: ServiceDeps, account: Account, ip: str = ""
) -> Result[Evaluation, Failure]:
    limited = verification_rate_limited(deps, account, ip, "verify-domain")
    if limited is not None:
        return limited
    blocked = domain_verification_blocked(account)
    if blocked is not None:
        return blocked
    proof_failure = domain_proof_failure(deps, account)
    if proof_failure is not None:
        return proof_failure
    now = deps.clock.now()
    deps.accounts.set_domain_verified(account.id, now)
    audit(deps, account, "account", "domain_verified", account.sending_domain)
    updated = must_get(deps, account.id)
    if updated.status is AccountStatus.PENDING_EMAIL:
        return evaluate(deps, updated, ip)
    approved = approve_if_identity_passed(deps, updated)
    return Ok(Evaluation(approved, assess(signals_for(deps, approved))))


def domain_verification_blocked(account: Account) -> Err[Failure] | None:
    if account.status in (
        AccountStatus.APPROVED,
        AccountStatus.REJECTED,
        AccountStatus.PERMANENTLY_BANNED,
        AccountStatus.SUSPENDED,
    ):
        return failure(FailureKind.CONFLICT, "already_decided", "Already decided.")
    if not account.email_verified:
        return failure(
            FailureKind.FORBIDDEN, "email_not_verified", "Verify email first."
        )
    return None


def domain_proof_failure(deps: ServiceDeps, account: Account) -> Err[Failure] | None:
    owner = deps.accounts.verified_domain_owner(account.sending_domain)
    if owner is not None and owner.id != account.id:
        audit(deps, account, "account", "domain_conflict", account.sending_domain)
        return failure(
            FailureKind.CONFLICT,
            "domain_already_verified",
            "Domain already verified by another account.",
        )
    records = deps.dns.txt_records(txt_name(account))
    if txt_value(account) not in records:
        audit(deps, account, "account", "domain_proof_failed", account.sending_domain)
        return failure(
            FailureKind.VALIDATION,
            "domain_proof_missing",
            "TXT record not found yet.",
        )
    return None


def evaluate(
    deps: ServiceDeps, account: Account, ip: str = ""
) -> Result[Evaluation, Failure]:
    limited = verification_rate_limited(deps, account, ip, "evaluate")
    if limited is not None:
        return limited
    if account.status is not AccountStatus.PENDING_EMAIL:
        return failure(FailureKind.CONFLICT, "already_decided", "Already decided.")
    if not account.email_verified:
        return failure(
            FailureKind.FORBIDDEN, "email_not_verified", "Verify email first."
        )
    assessment = assess(signals_for(deps, account))
    now = deps.clock.now()
    reason = ",".join(assessment.reasons) or "all_signals_clear"
    deps.accounts.set_risk(account.id, assessment.score, reason, now)
    status = status_for(assessment.outcome, deps.config.identity_check_enabled)
    deps.accounts.set_status(account.id, status, reason, now)
    updated = must_get(deps, account.id)
    audit(
        deps,
        updated,
        "system",
        f"risk_{assessment.outcome.value}",
        f"score={assessment.score} reasons={reason}",
    )
    return Ok(Evaluation(updated, assessment))


def verification_rate_limited(
    deps: ServiceDeps, account: Account, ip: str, action: str
) -> Err[Failure] | None:
    config = deps.config
    limit = (
        config.domain_verify_limit
        if action == "verify-domain"
        else config.evaluate_limit
    )
    key = f"{action}:{int(account.id)}:{ip}"
    if deps.rate_limiter.allow(key, limit, config.verification_window_seconds):
        return None
    return failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many attempts.")


def signals_for(deps: ServiceDeps, account: Account) -> Signals:
    now = deps.clock.now()
    email_domain = account.business_email.partition("@")[2]
    return Signals(
        email_otp_done=account.email_verified,
        domain_proof_done=account.domain_verified,
        email_domain_matches=email_domain == account.sending_domain,
        disposable_email=is_disposable_email(account.business_email),
        domain_age_days=deps.intel.domain_age_days(account.sending_domain, now),
        live_website=deps.intel.live_website(account.sending_domain),
        impersonation=screen_business_name(
            account.business_name, account.sending_domain
        ),
    )


def status_for(outcome: RiskOutcome, identity_enabled: bool = False) -> AccountStatus:
    if outcome is RiskOutcome.AUTO_APPROVE and identity_enabled:
        return AccountStatus.VERIFICATION_PENDING
    mapping = {
        RiskOutcome.AUTO_APPROVE: AccountStatus.APPROVED,
        RiskOutcome.AUTO_REJECT: AccountStatus.REJECTED,
        RiskOutcome.GREY_ZONE: AccountStatus.PENDING_REVIEW,
    }
    return mapping[outcome]


def approve_if_identity_passed(deps: ServiceDeps, account: Account) -> Account:
    if account.status is not AccountStatus.VERIFICATION_PENDING:
        return account
    if not (account.email_verified and account.domain_verified):
        return account
    if account.duplicate_identity:
        return account
    session = deps.identity_sessions.get_for_account(account.id)
    if session is None or not person_half_satisfied(session):
        return account
    now = deps.clock.now()
    deps.accounts.set_status(
        account.id, AccountStatus.APPROVED, "identity_verified", now
    )
    updated = must_get(deps, account.id)
    audit(deps, updated, "system", "account_verified", "identity_check_passed")
    return updated


def authenticate_account(
    deps: ServiceDeps, account_id: AccountId, token: str
) -> Result[Account, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if not token or not hmac.compare_digest(
        token_hash(token), account.account_token_hash
    ):
        return failure(FailureKind.UNAUTHORIZED, "bad_account_token", "Bad token.")
    return Ok(account)


def must_get(deps: ServiceDeps, account_id: AccountId) -> Account:
    account = deps.accounts.get(account_id)
    if account is None:
        raise LookupError("account vanished after write")
    return account


def audit(
    deps: ServiceDeps, account: Account, actor: str, action: str, detail: str
) -> None:
    deps.audit.append(AuditRecord(account.id, deps.clock.now(), actor, action, detail))


def txt_name(account: Account) -> str:
    return f"_claims-mailer.{account.sending_domain}"


def txt_value(account: Account) -> str:
    return f"{PROOF_PREFIX}{account.domain_proof_value}"


def otp_hash(deps: ServiceDeps, account_id: AccountId, code: str) -> str:
    key = hashlib.sha256(b"account-service:otp:" + deps.config.app_secret).digest()
    message = f"{int(account_id)}:{code}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def encode_token(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")
