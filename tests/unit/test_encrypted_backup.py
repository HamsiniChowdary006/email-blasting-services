import pytest

from mailer.infra.system.encrypted_backup import (
    BackupDecryptError,
    decrypt_backup,
    encrypt_backup,
)

PASSPHRASE = "correct horse battery staple"
PAYLOAD = b'{"ses_secret":"canary-secret-value","template":"hello"}'


def test_encrypted_backup_round_trip_hides_plaintext() -> None:
    blob = encrypt_backup(PAYLOAD, PASSPHRASE, salt=b"s" * 16, nonce=b"n" * 12)
    assert b"canary-secret-value" not in blob
    assert decrypt_backup(blob, PASSPHRASE) == PAYLOAD


def test_wrong_passphrase_fails() -> None:
    blob = encrypt_backup(PAYLOAD, PASSPHRASE, salt=b"s" * 16, nonce=b"n" * 12)
    with pytest.raises(BackupDecryptError):
        decrypt_backup(blob, "wrong passphrase value")


def test_tampered_backup_fails() -> None:
    blob = bytearray(
        encrypt_backup(PAYLOAD, PASSPHRASE, salt=b"s" * 16, nonce=b"n" * 12)
    )
    blob[-5] ^= 1
    with pytest.raises(BackupDecryptError):
        decrypt_backup(bytes(blob), PASSPHRASE)


def test_short_passphrase_rejected() -> None:
    with pytest.raises(ValueError, match="12"):
        encrypt_backup(PAYLOAD, "short", salt=b"s" * 16, nonce=b"n" * 12)
