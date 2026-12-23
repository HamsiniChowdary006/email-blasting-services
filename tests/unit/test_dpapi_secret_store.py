import ctypes
import stat
from pathlib import Path
from typing import cast

import pytest

from mailer.domain.errors import ProgrammerError
from mailer.domain.user_config import SES_SECRET_NAME, SecretValue
from mailer.infra.system.dpapi_secret_store import (
    CryptFunction,
    DataBlob,
    DpapiLibrary,
    DpapiSecretStore,
    WindowsDpapiProtector,
    build_secret_store,
    dpapi_path,
)
from mailer.infra.system.file_secret_store import FileSecretStore

CANARY_SECRET = "canarysecretphrasenotrealcredential"
OWNER_ONLY_MODE = 0o600
EXPECTED_FREES = 2


class ReversingProtector:
    def protect(self, plaintext: bytes) -> bytes:
        return plaintext[::-1]

    def unprotect(self, ciphertext: bytes) -> bytes:
        return ciphertext[::-1]


class FailingProtector:
    def protect(self, plaintext: bytes) -> bytes:
        raise ProgrammerError("DPAPI unavailable in this test.")

    def unprotect(self, ciphertext: bytes) -> bytes:
        raise ProgrammerError("DPAPI unavailable in this test.")


def test_dpapi_store_round_trip_never_writes_plaintext(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json.dpapi"
    store = DpapiSecretStore(path, ReversingProtector())
    store.set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    assert CANARY_SECRET not in path.read_text(encoding="utf-8")
    assert stat.S_IMODE(path.stat().st_mode) == OWNER_ONLY_MODE
    loaded = DpapiSecretStore(path, ReversingProtector()).get(SES_SECRET_NAME)
    assert loaded is not None
    assert loaded.value == CANARY_SECRET
    store.delete(SES_SECRET_NAME)
    assert store.get(SES_SECRET_NAME) is None


def test_windows_build_migrates_plaintext_store_into_dpapi(tmp_path: Path) -> None:
    plain_path = tmp_path / "secrets.json"
    FileSecretStore(plain_path).set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    store = build_secret_store(plain_path, "win32", ReversingProtector())

    assert isinstance(store, DpapiSecretStore)
    assert not plain_path.exists()
    assert CANARY_SECRET not in dpapi_path(plain_path).read_text(encoding="utf-8")
    loaded = store.get(SES_SECRET_NAME)
    assert loaded is not None
    assert loaded.value == CANARY_SECRET


def test_windows_dpapi_failure_never_falls_back_to_plaintext(tmp_path: Path) -> None:
    plain_path = tmp_path / "secrets.json"
    FileSecretStore(plain_path).set(SES_SECRET_NAME, SecretValue(CANARY_SECRET))

    with pytest.raises(ProgrammerError):
        build_secret_store(plain_path, "win32", FailingProtector())

    assert plain_path.exists()
    assert not dpapi_path(plain_path).exists()


def test_non_windows_build_uses_explicit_file_fallback(tmp_path: Path) -> None:
    store = build_secret_store(tmp_path / "secrets.json", "linux", FailingProtector())

    assert isinstance(store, FileSecretStore)


def test_windows_protector_without_windows_fails_explicitly() -> None:
    with pytest.raises(ProgrammerError, match="DPAPI is unavailable"):
        WindowsDpapiProtector()


class FakeCrypt32:
    def __init__(self) -> None:
        self.buffers: list[ctypes.Array[ctypes.c_char]] = []
        self.freed: list[int] = []
        self.flags: list[int] = []

    def transform(self, encrypt: bool) -> CryptFunction:
        def crypt_function(*args: object) -> int:
            data_in = args[0]
            flags = args[5]
            data_out = args[6]
            assert isinstance(flags, int)
            self.flags.append(flags)
            in_blob = ctypes.cast(
                cast(ctypes.c_void_p, data_in), ctypes.POINTER(DataBlob)
            ).contents
            out_blob = ctypes.cast(
                cast(ctypes.c_void_p, data_out), ctypes.POINTER(DataBlob)
            ).contents
            source = ctypes.string_at(in_blob.pbData, in_blob.cbData)
            transformed = source[::-1]
            buffer = ctypes.create_string_buffer(transformed, len(transformed))
            self.buffers.append(buffer)
            out_blob.cbData = len(transformed)
            out_blob.pbData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
            return 1

        return crypt_function

    def local_free(self, handle: ctypes.c_void_p) -> int:
        self.freed.append(int(handle.value or 0))
        return 0


def test_windows_protector_marshals_data_blobs_through_ctypes_boundary() -> None:
    fake = FakeCrypt32()
    library = DpapiLibrary(
        protect=fake.transform(encrypt=True),
        unprotect=fake.transform(encrypt=False),
        local_free=fake.local_free,
    )
    protector = WindowsDpapiProtector(library)

    ciphertext = protector.protect(b"secret-bytes")
    plaintext = protector.unprotect(ciphertext)

    assert ciphertext == b"secret-bytes"[::-1]
    assert plaintext == b"secret-bytes"
    assert fake.flags == [0x1, 0x1]
    assert len(fake.freed) == EXPECTED_FREES
    assert all(handle != 0 for handle in fake.freed)


def test_windows_protector_reports_crypt_failure() -> None:
    library = DpapiLibrary(
        protect=lambda *_args: 0,
        unprotect=lambda *_args: 0,
        local_free=lambda _handle: 0,
    )

    with pytest.raises(ProgrammerError, match="DPAPI is unavailable"):
        WindowsDpapiProtector(library).protect(b"secret-bytes")
