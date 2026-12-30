from mailer.domain.errors import Err, Ok, Result
from service.application import activation
from service.application.accounts import audit, failure
from service.application.types import Failure, FailureKind, LicenseGrant, ServiceDeps
from service.domain.license_token import (
    DEFAULT_LICENSE_LIFETIME,
    issue_license,
    verify_license,
)
from service.domain.records import Account, AccountStatus, LicenseClaims, encode_token

TOKEN_ID_BYTES = 16


def issue_for_account(
    deps: ServiceDeps, account: Account
) -> Result[LicenseGrant, Failure]:
    config = deps.config
    if not deps.rate_limiter.allow(
        f"license:{int(account.id)}",
        config.license_account_limit,
        config.license_window_seconds,
    ):
        return failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many requests.")
    if account.status is not AccountStatus.APPROVED:
        audit(
            deps, account, "account", "license_denied", f"status={account.status.value}"
        )
        return failure(
            FailureKind.FORBIDDEN,
            "not_approved",
            "Only approved accounts get a license.",
        )
    if not activation.notice_issued(deps, account.id):
        audit(
            deps,
            account,
            "account",
            "license_denied",
            "activation=Approved notice=missing",
        )
        return failure(
            FailureKind.FORBIDDEN,
            "activation_notice_pending",
            "Verification is still in progress.",
        )
    now = deps.clock.now()
    claims = LicenseClaims(
        account.id,
        account.sending_domain,
        now,
        now + DEFAULT_LICENSE_LIFETIME,
        encode_token(deps.secrets.token_bytes(TOKEN_ID_BYTES)),
    )
    issued = issue_license(deps.config.app_secret, claims)
    if isinstance(issued, Err):
        return failure(FailureKind.VALIDATION, issued.error, "License not issued.")
    deps.licenses.revoke_all_for_account(account.id, now)
    deps.licenses.record_issued(claims.token_id, account.id, claims.expires_at)
    audit(deps, account, "account", "license_issued", f"jti={claims.token_id}")
    return Ok(LicenseGrant(issued.value, claims.expires_at, account))


def refresh_license(
    deps: ServiceDeps, account: Account, current_token: str
) -> Result[LicenseGrant, Failure]:
    checked = verify_license(deps.config.app_secret, current_token, deps.clock.now())
    if isinstance(checked, Err):
        return failure(FailureKind.UNAUTHORIZED, checked.error, "License invalid.")
    if checked.value.account_id != account.id:
        return failure(FailureKind.UNAUTHORIZED, "wrong_account", "License mismatch.")
    if deps.licenses.is_revoked(checked.value.token_id):
        return failure(FailureKind.FORBIDDEN, "license_revoked", "License revoked.")
    grant = issue_for_account(deps, account)
    if isinstance(grant, Ok):
        audit(deps, account, "account", "license_refreshed", "online_refresh")
    return grant


def revoke_license(
    deps: ServiceDeps, account: Account, token: str
) -> Result[None, Failure]:
    checked = verify_license(deps.config.app_secret, token, deps.clock.now())
    if isinstance(checked, Err) and checked.error != "license_expired":
        return failure(FailureKind.VALIDATION, checked.error, "License invalid.")
    if isinstance(checked, Ok) and checked.value.account_id != account.id:
        return failure(FailureKind.UNAUTHORIZED, "wrong_account", "License mismatch.")
    if isinstance(checked, Ok):
        deps.licenses.revoke(checked.value.token_id, deps.clock.now())
        audit(deps, account, "account", "license_revoked", checked.value.token_id)
    return Ok(None)


def verify_for_desktop(deps: ServiceDeps, token: str) -> Result[LicenseClaims, Failure]:
    checked = verify_license(deps.config.app_secret, token, deps.clock.now())
    if isinstance(checked, Err):
        return failure(FailureKind.UNAUTHORIZED, checked.error, "License invalid.")
    if deps.licenses.is_revoked(checked.value.token_id):
        return failure(FailureKind.FORBIDDEN, "license_revoked", "License revoked.")
    account = deps.accounts.get(checked.value.account_id)
    if account is None or account.status is not AccountStatus.APPROVED:
        return failure(FailureKind.FORBIDDEN, "not_approved", "Account not approved.")
    if not activation.notice_issued(deps, account.id):
        return failure(
            FailureKind.FORBIDDEN,
            "activation_notice_pending",
            "Verification is still in progress.",
        )
    return Ok(checked.value)
