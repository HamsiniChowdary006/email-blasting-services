from dataclasses import dataclass

from service.application.accounts import must_get
from service.application.types import ServiceDeps
from service.domain.identity import (
    MAX_IDENTITY_ATTEMPTS,
    IdentitySession,
    can_start,
)
from service.domain.records import Account, AccountStatus

STARTABLE_STATUSES = frozenset(
    {AccountStatus.PENDING_REVIEW, AccountStatus.VERIFICATION_PENDING}
)
HIDDEN_STATUSES = frozenset(
    {AccountStatus.HUMAN_REVIEW, AccountStatus.PERMANENTLY_BANNED}
)


@dataclass(frozen=True)
class PublicVerificationProgress:
    status: str
    identity_check_available: bool = False
    documents_required: bool = False


def public_verification_progress(
    deps: ServiceDeps, account: Account, session: IdentitySession
) -> PublicVerificationProgress:
    terminal = {
        AccountStatus.APPROVED: "verified",
        AccountStatus.PENDING_EMAIL: "email_verification_required",
        AccountStatus.SUSPENDED: "suspended",
        AccountStatus.REJECTED: "rejected",
    }
    status = terminal.get(account.status)
    if status is not None:
        return PublicVerificationProgress(status)
    if account.status in HIDDEN_STATUSES or account.duplicate_identity:
        return PublicVerificationProgress("verification_in_progress")
    refreshed = must_get(deps, account.id)
    if refreshed.status in HIDDEN_STATUSES or refreshed.duplicate_identity:
        return PublicVerificationProgress("verification_in_progress")
    return PublicVerificationProgress(
        status="verification_in_progress",
        identity_check_available=identity_check_available(deps, refreshed, session),
        documents_required=refreshed.status is AccountStatus.PENDING_REVIEW,
    )


def identity_check_available(
    deps: ServiceDeps, account: Account, session: IdentitySession
) -> bool:
    return (
        deps.config.identity_check_enabled
        and deps.identity_provider is not None
        and account.status in STARTABLE_STATUSES
        and account.email_verified
        and account.verification_attempts < MAX_IDENTITY_ATTEMPTS
        and can_start(session.state)
    )
