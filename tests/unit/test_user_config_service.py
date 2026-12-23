from datetime import UTC, datetime

from tests.fakes.repositories import FakeAuditRepository, FakeTransactions
from tests.fakes.system import FakeClock
from tests.fakes.user_config import (
    FakeSecretStore,
    FakeUserConfigRepository,
    sample_draft,
    sample_user_config,
)

from mailer.application.user_config import UserConfigDeps, UserConfigService
from mailer.domain.errors import Err, Ok
from mailer.domain.user_config import SES_SECRET_NAME, SecretValue

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
CANARY_SECRET = "canarysecretphrasenotrealcredential"
ACCESS_KEY = "AKIAIOSFODNN7EXAMPLE"


def make_service() -> tuple[
    UserConfigService, FakeUserConfigRepository, FakeSecretStore, FakeAuditRepository
]:
    repository = FakeUserConfigRepository()
    secrets = FakeSecretStore()
    audit = FakeAuditRepository()
    service = UserConfigService(
        UserConfigDeps(repository, secrets, audit, FakeTransactions(), FakeClock(NOW))
    )
    return service, repository, secrets, audit


def test_save_persists_config_and_secret_separately() -> None:
    service, repository, secrets, _audit = make_service()

    result = service.save(
        sample_draft(ses_access_key_id=ACCESS_KEY), CANARY_SECRET, False
    )

    assert isinstance(result, Ok)
    assert repository.config == result.value
    stored = secrets.get(SES_SECRET_NAME)
    assert stored is not None
    assert stored.value == CANARY_SECRET
    assert CANARY_SECRET not in repr(repository.config)


def test_save_without_secret_text_keeps_stored_secret() -> None:
    service, _repository, secrets, _audit = make_service()
    secrets.set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    result = service.save(sample_draft(ses_access_key_id=ACCESS_KEY), "", False)

    assert isinstance(result, Ok)
    stored = secrets.get(SES_SECRET_NAME)
    assert stored is not None and stored.value == CANARY_SECRET


def test_save_can_remove_stored_secret() -> None:
    service, _repository, secrets, _audit = make_service()
    secrets.set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    result = service.save(sample_draft(), "", True)

    assert isinstance(result, Ok)
    assert secrets.get(SES_SECRET_NAME) is None
    assert service.secret_stored() is False


def test_secret_without_access_key_is_rejected_and_nothing_is_saved() -> None:
    service, repository, secrets, _audit = make_service()

    result = service.save(sample_draft(), CANARY_SECRET, False)

    assert isinstance(result, Err)
    assert repository.config is None
    assert secrets.get(SES_SECRET_NAME) is None


def test_invalid_draft_saves_nothing() -> None:
    service, repository, secrets, _audit = make_service()

    result = service.save(sample_draft(daily_cap="9999"), CANARY_SECRET, False)

    assert isinstance(result, Err)
    assert repository.config is None
    assert secrets.get(SES_SECRET_NAME) is None


def test_audit_records_changed_field_names_never_values() -> None:
    service, _repository, _secrets, audit = make_service()
    service.seed(sample_user_config(), None)

    service.save(
        sample_draft(business_name="New Name", ses_access_key_id=ACCESS_KEY),
        CANARY_SECRET,
        False,
    )

    entry = audit.entries[-1]
    assert entry.action == "user_config_saved"
    assert "business_name" in entry.detail["fields"]
    assert "ses_secret" in entry.detail["fields"]
    assert CANARY_SECRET not in str(entry.detail)
    assert ACCESS_KEY not in str(entry.detail)
    assert "New Name" not in str(entry.detail)


def test_seed_only_fills_an_empty_store() -> None:
    service, repository, secrets, _audit = make_service()
    first = sample_user_config(business_name="First")

    assert service.seed(first, SecretValue(CANARY_SECRET)) is True
    assert service.seed(sample_user_config(business_name="Second"), None) is False

    assert repository.config == first
    stored = secrets.get(SES_SECRET_NAME)
    assert stored is not None and stored.value == CANARY_SECRET


def test_credentials_reflect_config_and_secret_store() -> None:
    service, _repository, _secrets, _audit = make_service()
    assert service.credentials() is None

    service.seed(sample_user_config(), None)
    default_chain = service.credentials()
    assert default_chain is not None
    assert default_chain.access_key_id is None
    assert default_chain.secret is None

    service.save(sample_draft(ses_access_key_id=ACCESS_KEY), CANARY_SECRET, False)
    explicit = service.credentials()
    assert explicit is not None
    assert explicit.access_key_id is not None
    assert explicit.access_key_id.value == ACCESS_KEY
    assert explicit.secret is not None
    assert explicit.secret.value == CANARY_SECRET
    assert CANARY_SECRET not in repr(explicit)
