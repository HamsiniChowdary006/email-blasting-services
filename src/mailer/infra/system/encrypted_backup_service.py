import json
from dataclasses import dataclass

from mailer.domain.backup import BackupError
from mailer.domain.ports import AuditRepository, Clock, SecretSource, SecretStore
from mailer.domain.user_config import SES_SECRET_NAME, SecretValue, parse_secret_value
from mailer.infra.db.backup_snapshot import (
    BackupSnapshotError,
    export_snapshot,
    restore_snapshot,
)
from mailer.infra.db.database import Database
from mailer.infra.system.encrypted_backup import (
    NONCE_BYTES,
    SALT_BYTES,
    BackupDecryptError,
    decrypt_backup,
    encrypt_backup,
)

BACKUP_VERSION = 1


@dataclass(frozen=True)
class BackupDeps:
    database: Database
    secret_store: SecretStore
    secrets: SecretSource
    audit: AuditRepository
    clock: Clock


class EncryptedBackupService:
    def __init__(self, deps: BackupDeps) -> None:
        self._deps = deps

    def export(self, passphrase: str) -> bytes:
        secret = self._deps.secret_store.get(SES_SECRET_NAME)
        payload = {
            "version": BACKUP_VERSION,
            "tables": export_snapshot(self._deps.database),
            "ses_secret": secret.value if secret is not None else None,
        }
        try:
            blob = encrypt_backup(
                json.dumps(payload, separators=(",", ":"), sort_keys=True).encode(),
                passphrase,
                salt=self._deps.secrets.token_bytes(SALT_BYTES),
                nonce=self._deps.secrets.token_bytes(NONCE_BYTES),
            )
        except ValueError as error:
            raise BackupError(str(error)) from error
        self._deps.audit.append(
            self._deps.clock.now(), "client", "encrypted_backup_exported", {}
        )
        return blob

    def restore(self, blob: bytes, passphrase: str) -> None:
        try:
            payload = json.loads(decrypt_backup(blob, passphrase).decode())
            if (
                not isinstance(payload, dict)
                or set(payload) != {"version", "tables", "ses_secret"}
                or type(payload.get("version")) is not int
                or payload.get("version") != BACKUP_VERSION
            ):
                raise BackupError("Backup file is not recognised.")
            secret = _secret(payload.get("ses_secret"))
            restore_snapshot(self._deps.database, payload.get("tables"))
        except BackupError:
            raise
        except (
            BackupDecryptError,
            BackupSnapshotError,
            ValueError,
            RecursionError,
        ) as error:
            raise BackupError("Backup could not be opened.") from error
        if secret is None:
            self._deps.secret_store.delete(SES_SECRET_NAME)
        else:
            self._deps.secret_store.set(SES_SECRET_NAME, secret)
        self._deps.audit.append(
            self._deps.clock.now(), "client", "encrypted_backup_restored", {}
        )


def _secret(value: object) -> SecretValue | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BackupError("Backup could not be opened.")
    result = parse_secret_value(value)
    if not hasattr(result, "value"):
        raise BackupError("Backup could not be opened.")
    parsed = result.value
    if not isinstance(parsed, SecretValue):
        raise BackupError("Backup could not be opened.")
    return parsed
