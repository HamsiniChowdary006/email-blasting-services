import base64
import ctypes
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from mailer.domain.errors import ProgrammerError
from mailer.domain.ports import SecretStore
from mailer.domain.user_config import SecretName, SecretValue
from mailer.infra.system.file_secret_store import (
    FileSecretStore,
    require_safe_name,
    write_owner_only,
)

CRYPTPROTECT_UI_FORBIDDEN = 0x1
UNREADABLE = (
    "Secret store is unreadable; delete it and enter the secret again in Settings."
)
DPAPI_UNAVAILABLE = (
    "Windows DPAPI is unavailable, so secrets cannot be stored safely on this "
    "computer. Nothing was saved in plain text."
)


class DataProtector(Protocol):
    def protect(self, plaintext: bytes) -> bytes: ...

    def unprotect(self, ciphertext: bytes) -> bytes: ...


class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_byte))]


CryptFunction = Callable[..., int]
LocalFreeFunction = Callable[..., int]


@dataclass(frozen=True)
class DpapiLibrary:
    protect: CryptFunction
    unprotect: CryptFunction
    local_free: LocalFreeFunction


class Crypt32Library(Protocol):
    CryptProtectData: CryptFunction
    CryptUnprotectData: CryptFunction


class Kernel32Library(Protocol):
    LocalFree: LocalFreeFunction


def load_windows_library(name: str) -> object:
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise ProgrammerError(DPAPI_UNAVAILABLE)
    try:
        return cast(object, loader(name))
    except OSError as error:
        raise ProgrammerError(DPAPI_UNAVAILABLE) from error


class WindowsDpapiProtector:
    def __init__(self, library: DpapiLibrary | None = None) -> None:
        self._library = library if library is not None else load_dpapi_library()

    def protect(self, plaintext: bytes) -> bytes:
        return self._transform(plaintext, encrypt=True)

    def unprotect(self, ciphertext: bytes) -> bytes:
        return self._transform(ciphertext, encrypt=False)

    def _transform(self, data: bytes, encrypt: bool) -> bytes:
        buffer = ctypes.create_string_buffer(data, len(data))
        data_in = DataBlob(
            len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
        )
        data_out = DataBlob(0, None)
        function = self._library.protect if encrypt else self._library.unprotect
        succeeded = function(
            ctypes.byref(data_in),
            None,
            None,
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(data_out),
        )
        if not succeeded or not data_out.pbData:
            raise ProgrammerError(DPAPI_UNAVAILABLE)
        try:
            return ctypes.string_at(data_out.pbData, data_out.cbData)
        finally:
            self._library.local_free(ctypes.cast(data_out.pbData, ctypes.c_void_p))


def load_dpapi_library() -> DpapiLibrary:
    crypt32 = cast(Crypt32Library, load_windows_library("crypt32"))
    kernel32 = cast(Kernel32Library, load_windows_library("kernel32"))
    return DpapiLibrary(
        protect=crypt32.CryptProtectData,
        unprotect=crypt32.CryptUnprotectData,
        local_free=kernel32.LocalFree,
    )


class DpapiSecretStore:
    def __init__(self, path: Path, protector: DataProtector | None = None) -> None:
        self._path = path
        self._protector = (
            protector if protector is not None else WindowsDpapiProtector()
        )

    def get(self, name: SecretName) -> SecretValue | None:
        require_safe_name(name)
        encoded = self._read_values().get(str(name))
        if encoded is None:
            return None
        try:
            plaintext = self._protector.unprotect(base64.b64decode(encoded))
            return SecretValue(plaintext.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise ProgrammerError(UNREADABLE) from error

    def set(self, name: SecretName, value: SecretValue) -> None:
        require_safe_name(name)
        ciphertext = self._protector.protect(value.value.encode("utf-8"))
        values = self._read_values()
        values[str(name)] = base64.b64encode(ciphertext).decode("ascii")
        self._write_values(values)

    def delete(self, name: SecretName) -> None:
        require_safe_name(name)
        values = self._read_values()
        if values.pop(str(name), None) is not None:
            self._write_values(values)

    def _read_values(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            parsed: object = json.loads(self._path.read_text(encoding="utf-8"))
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            RecursionError,
        ) as error:
            raise ProgrammerError(UNREADABLE) from error
        if not isinstance(parsed, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in parsed.items()
        ):
            raise ProgrammerError(UNREADABLE)
        return cast(dict[str, str], parsed)

    def _write_values(self, values: dict[str, str]) -> None:
        write_owner_only(self._path, json.dumps(values, sort_keys=True).encode())


def dpapi_path(plain_path: Path) -> Path:
    return plain_path.with_name(plain_path.name + ".dpapi")


def build_secret_store(
    plain_path: Path,
    platform_name: str | None = None,
    protector: DataProtector | None = None,
) -> SecretStore:
    chosen_platform = platform_name if platform_name is not None else sys.platform
    if chosen_platform != "win32":
        return FileSecretStore(plain_path)
    store = DpapiSecretStore(dpapi_path(plain_path), protector)
    migrate_plain_store(plain_path, store)
    return store


def migrate_plain_store(plain_path: Path, store: DpapiSecretStore) -> None:
    if not plain_path.exists():
        return
    legacy = FileSecretStore(plain_path)
    for name, value in legacy.read_values().items():
        secret_name = SecretName(name)
        if store.get(secret_name) is None:
            store.set(secret_name, SecretValue(value))
    plain_path.unlink()
