from dataclasses import replace
from typing import TypeVar

from mailer.domain.errors import Err, Ok, Result
from service.application import identity, review
from service.application.review import DocumentUpload
from service.application.types import Failure, ServiceDeps
from service.domain.identity import (
    IdentityDecision,
    IdentityNameMatch,
    IdentitySession,
)
from service.domain.records import (
    Account,
    AccountId,
    AccountStatus,
    DocumentKind,
    NewAccount,
)
from service.infra.identity_fake import FakeIdentityProvider, ScriptedIdentityDetails
from tests.fakes.service_env import START, ServiceEnv

GENERIC_WAIT = {
    "status": "verification_in_progress",
    "identity_check_available": False,
    "documents_required": False,
}
BUSINESS_KINDS = (
    DocumentKind.BUSINESS_REGISTRATION,
    DocumentKind.AUTHORISATION_PROOF,
    DocumentKind.SAMPLE_EMAIL,
)


def grey_account(
    env: ServiceEnv, status: AccountStatus = AccountStatus.PENDING_REVIEW
) -> Account:
    return seeded_account(env, status, "asha@asha-traders.example")


def seeded_account(
    env: ServiceEnv,
    status: AccountStatus,
    email: str,
    domain_verified: bool = True,
) -> Account:
    deps = env.deps
    domain = email.partition("@")[2]
    account_id = deps.accounts.create(
        NewAccount(
            "Asha Rao",
            "Asha Traders",
            email,
            domain,
            "Customer updates",
            "proof-value",
            "token-hash",
        ),
        START,
    )
    deps.accounts.set_email_verified(account_id, START)
    if domain_verified:
        deps.accounts.set_domain_verified(account_id, START)
    deps.accounts.set_status(account_id, status, "seeded", START)
    return must_account(deps, account_id)


def must_account(deps: ServiceDeps, account_id: AccountId) -> Account:
    account = deps.accounts.get(account_id)
    assert account is not None
    return account


def enabled_deps(env: ServiceEnv) -> tuple[ServiceDeps, FakeIdentityProvider]:
    fake = FakeIdentityProvider(env.clock)
    deps = replace(
        env.deps,
        config=replace(env.deps.config, identity_check_enabled=True),
        identity_provider=fake,
    )
    return deps, fake


def upload(
    deps: ServiceDeps, account: Account, kinds: tuple[DocumentKind, ...]
) -> None:
    for kind in kinds:
        result = review.upload_document(
            deps,
            account,
            DocumentUpload(kind, f"{kind.value}.txt", "text/plain", b"body text " * 10),
        )
        assert isinstance(result, Ok)


def started_session_id(deps: ServiceDeps, account: Account) -> str:
    result = identity.start_identity_check(deps, account.id)
    assert isinstance(result, Ok)
    session_id = result.value.session.provider_session_id
    assert session_id is not None
    assert result.value.start_url
    return session_id


def decided_session(
    deps: ServiceDeps,
    fake: FakeIdentityProvider,
    account: Account,
    decision: IdentityDecision,
    name_match: IdentityNameMatch = IdentityNameMatch.MATCH,
) -> IdentitySession:
    session_id = started_session_id(deps, account)
    outcome = fake.script_outcome(
        session_id, decision, ScriptedIdentityDetails(name_match=name_match)
    )
    result = identity.record_identity_outcome(deps, outcome)
    assert isinstance(result, Ok)
    return result.value


Value = TypeVar("Value")


def error_code(result: Result[Value, Failure]) -> str:
    assert isinstance(result, Err)
    return result.error.code


def audit_actions(deps: ServiceDeps, account: Account) -> list[str]:
    return [event.action for event in deps.audit.list_for_account(account.id)]
