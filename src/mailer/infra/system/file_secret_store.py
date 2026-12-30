import json
import os
import re
from pathlib import Path
from typing import cast

from mailer.domain.errors import ProgrammerError
from mailer.domain.user_config import SecretName, SecretValue

NAME_PATTERN = re.compile(r"^[a-z0-9_.-]+$")
OWNER_ONLY = 0o600


class FileSecretStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def get(self, name: SecretName) -> SecretValue | None:
        require_safe_name(name)
        value = self.read_values().get(str(name))
        return SecretValue(value) if value is not None else None

    def set(self, name: SecretName, value: SecretValue) -> None:
        require_safe_name(name)
        values = self.read_values()
        values[str(name)] = value.value
        self.write_values(values)

    def delete(self, name: SecretName) -> None:
        require_safe_name(name)
        values = self.read_values()
        if values.pop(str(name), None) is not None:
            self.write_values(values)

    def read_values(self) -> dict[str, str]:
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
            raise ProgrammerError(
                "Secret store file is unreadable; restore it or delete it and "
                "enter the secret again in Settings."
            ) from error
        if not isinstance(parsed, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in parsed.items()
        ):
            raise ProgrammerError(
                "Secret store file is unreadable; restore it or delete it and "
                "enter the secret again in Settings."
            )
        return cast(dict[str, str], parsed)

    def write_values(self, values: dict[str, str]) -> None:
        write_owner_only(self._path, json.dumps(values, sort_keys=True).encode())


def write_owner_only(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, OWNER_ONLY)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, OWNER_ONLY)
        os.write(descriptor, content)
    finally:
        os.close(descriptor)
    os.replace(temporary, path)
    if os.name != "nt":
        os.chmod(path, OWNER_ONLY)


def require_safe_name(name: SecretName) -> None:
    if NAME_PATTERN.fullmatch(str(name)) is None:
        raise ProgrammerError("Secret names must be lowercase identifiers.")
