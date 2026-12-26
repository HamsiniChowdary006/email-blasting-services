from dataclasses import replace
from pathlib import Path

from tests.fakes.identity_helpers import error_code, must_account, seeded_account
from tests.fakes.service_env import make_service_env

from mailer.domain.errors import Ok
from service.application import accounts as account_cases
from service.application.types import ServiceDeps
from service.domain.records import Account, AccountStatus, txt_name, txt_value

PENDING = AccountStatus.VERIFICATION_PENDING
EMAIL = "asha@asha-traders.example"


def proof_details(env_deps: ServiceDeps, account: Account) -> list[str]:
    return [
        event.detail
        for event in env_deps.audit.list_for_account(account.id)
        if event.action == "domain_proof_failed"
    ]


def test_stored_proof_with_whitespace_matches_clean_dns_record(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, EMAIL, domain_verified=False)
    padded = replace(account, domain_proof_value=f"  {account.domain_proof_value}\n")
    env.dns.add(txt_name(account), txt_value(account))
    result = account_cases.verify_domain(env.deps, padded)
    assert isinstance(result, Ok)
    assert must_account(env.deps, account.id).domain_verified


def test_dns_record_with_whitespace_and_quotes_matches(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, EMAIL, domain_verified=False)
    env.dns.add(txt_name(account), f'  "{txt_value(account)}" \n')
    result = account_cases.verify_domain(env.deps, account)
    assert isinstance(result, Ok)
    assert must_account(env.deps, account.id).domain_verified


def test_genuine_mismatch_audits_found_but_mismatch(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, EMAIL, domain_verified=False)
    env.dns.add(txt_name(account), "claims-mailer-verify=some other value")
    result = account_cases.verify_domain(env.deps, account)
    assert error_code(result) == "domain_proof_missing"
    details = proof_details(env.deps, account)
    assert len(details) == 1
    detail = details[0]
    assert "found_but_mismatch" in detail
    assert "records=1" in detail
    assert f"expected_len={len(txt_value(account))}" in detail
    assert "record_lens=" in detail
    assert "expected_sha=" in detail
    assert "record_shas=" in detail
    assert txt_value(account) not in detail
    assert "some other value" not in detail


def test_no_records_audits_not_found(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    account = seeded_account(env, PENDING, EMAIL, domain_verified=False)
    result = account_cases.verify_domain(env.deps, account)
    assert error_code(result) == "domain_proof_missing"
    details = proof_details(env.deps, account)
    assert len(details) == 1
    assert "not_found" in details[0]
    assert "records=0" in details[0]
