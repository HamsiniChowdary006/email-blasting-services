from typing import Protocol

MIN_BACKUP_PASSPHRASE_LENGTH = 12


class BackupError(ValueError):
    pass


class EncryptedBackup(Protocol):
    def export(self, passphrase: str) -> bytes: ...

    def restore(self, blob: bytes, passphrase: str) -> None: ...
