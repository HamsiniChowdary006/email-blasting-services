import configparser
from pathlib import Path, PurePosixPath

import pytest
from tools.checks.import_contracts import (
    CONTRACT_NAMES,
    import_violation,
    module_name,
)
from tools.checks.import_contracts import (
    check as check_import_contracts,
)

EXPECTED_CONTRACTS = {
    "domain": (
        "mailer.domain",
        {"mailer.application", "mailer.infra", "mailer.web"},
    ),
    "application": ("mailer.application", {"mailer.infra", "mailer.web"}),
    "web": ("mailer.web", {"mailer.infra"}),
    "infra": ("mailer.infra", {"mailer.application", "mailer.web"}),
    "boto3": ("mailer", {"boto3", "botocore"}),
    "sqlite3": ("mailer", {"sqlite3"}),
    "openpyxl": ("mailer", {"openpyxl"}),
    "csv": ("mailer", {"csv"}),
    "service-domain": (
        "service.domain",
        {"service.application", "service.infra", "service.web"},
    ),
    "service-application": ("service.application", {"service.infra", "service.web"}),
    "service-web": ("service.web", {"service.infra"}),
    "service-infra": ("service.infra", {"service.application", "service.web"}),
    "service-sqlite3": ("service", {"sqlite3"}),
    "service-boto3": ("service", {"boto3", "botocore"}),
    "service-psycopg": ("service", {"psycopg"}),
}
EXPECTED_IMPORT_ALLOWANCES = {
    "boto3": {
        "mailer.infra.mail.ses_gateway -> boto3",
        "mailer.infra.mail.ses_gateway -> botocore",
    },
    "sqlite3": {
        "mailer.infra.db -> sqlite3",
        "mailer.infra.db.* -> sqlite3",
    },
    "openpyxl": {
        "mailer.infra.files -> openpyxl",
        "mailer.infra.files.* -> openpyxl",
    },
    "csv": {
        "mailer.infra.files -> csv",
        "mailer.infra.files.* -> csv",
    },
    "service-sqlite3": {
        "service.infra.db -> sqlite3",
    },
    "service-psycopg": {
        "service.infra.postgres_db -> psycopg",
    },
    "service-boto3": {
        "service.infra.otp_mail -> boto3",
        "service.infra.otp_mail -> botocore",
        "service.infra.otp_mail -> mailer.infra.mail.ses_gateway",
    },
}


def test_import_contract_configuration_has_every_canary_target() -> None:
    config = configparser.ConfigParser()
    config.read(Path(__file__).resolve().parents[2] / ".importlinter")
    import_linter_contracts = set(EXPECTED_CONTRACTS)
    assert set(config.sections()) - {"importlinter"} == {
        f"importlinter:contract:{contract}" for contract in import_linter_contracts
    }
    for contract, (source, forbidden) in EXPECTED_CONTRACTS.items():
        section = config[f"importlinter:contract:{contract}"]
        assert section["type"] == "forbidden"
        assert section["source_modules"].split() == [source]
        assert set(section["forbidden_modules"].split()) == forbidden
        if contract in EXPECTED_IMPORT_ALLOWANCES:
            allowances = {
                line.strip()
                for line in section["ignore_imports"].splitlines()
                if line.strip()
            }
            assert allowances == EXPECTED_IMPORT_ALLOWANCES[contract]
            assert section["unmatched_ignore_imports_alerting"] == "none"


@pytest.mark.parametrize(
    ("importer", "imported", "contract"),
    [
        ("mailer.domain.scheduler", "mailer.infra.db.repository", "domain"),
        ("mailer.application.sending", "mailer.web.routes", "application"),
        ("mailer.web.routes", "mailer.infra.db.repository", "web"),
        ("mailer.infra.db.repository", "mailer.application.sending", "infra"),
        ("mailer.web.routes", "boto3.session", "boto3"),
        ("mailer.web.routes", "botocore.exceptions", "boto3"),
        ("mailer.domain.values", "sqlite3", "sqlite3"),
        ("mailer.web.uploads", "openpyxl", "openpyxl"),
        ("mailer.domain.importing", "csv", "csv"),
        ("mailer.application.sending", "mailer.infra.db.repository", "composition"),
    ],
)
def test_import_contract_canary_rejects_forbidden_dependency(
    tmp_path: Path,
    importer: str,
    imported: str,
    contract: str,
) -> None:
    assert contract in CONTRACT_NAMES
    parts = importer.split(".")[1:]
    sample = tmp_path.joinpath("src", "mailer", *parts[:-1], f"{parts[-1]}.py")
    sample.parent.mkdir(parents=True)
    sample.write_text(f"import {imported}\n", encoding="utf-8")
    assert check_import_contracts(tmp_path)

    assert import_violation(importer, imported, contract)


def test_import_contract_checker_uses_package_relative_module_names(
    tmp_path: Path,
) -> None:
    package = tmp_path / "src" / "mailer" / "domain"
    package.mkdir(parents=True)
    sample = package / "sample.py"
    sample.write_text("import mailer.infra.db\n", encoding="utf-8")

    assert module_name(PurePosixPath(sample.relative_to(tmp_path).as_posix())) == (
        "mailer.domain.sample"
    )


@pytest.mark.parametrize(
    ("importer", "imported", "contract"),
    [
        ("service.domain.risk", "service.infra.db", "service-domain"),
        ("service.application.accounts", "service.web.app", "service-application"),
        ("service.web.app", "service.infra.db", "service-web"),
        ("service.infra.db", "service.application.accounts", "service-infra"),
        ("service.domain.risk", "sqlite3", "service-sqlite3"),
        ("service.web.app", "boto3", "service-boto3"),
        ("service.web.app", "psycopg", "service-psycopg"),
        ("service.infra.repositories", "psycopg", "service-psycopg"),
    ],
)
def test_service_import_contract_canary(
    importer: str, imported: str, contract: str
) -> None:
    assert contract in CONTRACT_NAMES
    assert import_violation(importer, imported, contract)


def test_composition_roots_may_import_infrastructure() -> None:
    assert not import_violation(
        "mailer.bootstrap", "mailer.infra.db.database", "composition"
    )
    assert not import_violation(
        "mailer.desktop", "mailer.infra.db.database", "composition"
    )
    assert not import_violation(
        "mailer.bootstrap_support", "mailer.infra.db.database", "composition"
    )
    assert import_violation(
        "mailer.resources", "mailer.infra.db.database", "composition"
    )
