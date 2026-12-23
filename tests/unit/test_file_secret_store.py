import stat
from pathlib import Path

import pytest

from mailer.domain.errors import ProgrammerError
from mailer.domain.user_config import SES_SECRET_NAME, SecretName, SecretValue
from mailer.infra.system.file_secret_store import FileSecretStore

CANARY_SECRET = "canarysecretphrasenotrealcredential"
OWNER_ONLY_MODE = 0o600


def test_file_secret_store_round_trip_and_delete(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path / "data" / "secrets.json")

    assert store.get(SES_SECRET_NAME) is None
    store.set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    loaded = FileSecretStore(tmp_path / "data" / "secrets.json").get(SES_SECRET_NAME)
    assert loaded is not None
    assert loaded.value == CANARY_SECRET
    store.delete(SES_SECRET_NAME)
    assert store.get(SES_SECRET_NAME) is None


def test_file_secret_store_file_is_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    FileSecretStore(path).set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    assert stat.S_IMODE(path.stat().st_mode) == OWNER_ONLY_MODE


def test_file_secret_store_keeps_other_secrets(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path / "secrets.json")
    other = SecretName("other_secret")
    store.set(other, SecretValue("other-secret-value-123"))
    store.set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))
    store.delete(SES_SECRET_NAME)

    kept = store.get(other)
    assert kept is not None
    assert kept.value == "other-secret-value-123"


def test_corrupt_secret_store_fails_without_echoing_content(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    path.write_text(CANARY_SECRET, encoding="utf-8")

    with pytest.raises(ProgrammerError) as raised:
        FileSecretStore(path).get(SES_SECRET_NAME)

    assert CANARY_SECRET not in str(raised.value)


def test_secret_store_rejects_unsafe_names(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path / "secrets.json")

    with pytest.raises(ProgrammerError):
        store.set(SecretName("../escape"), SecretValue(CANARY_SECRET))
