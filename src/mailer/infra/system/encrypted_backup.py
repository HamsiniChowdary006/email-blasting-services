import base64
import binascii
import json

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FORMAT = "claims-mailer-encrypted-backup"
VERSION = 1
MIN_PASSPHRASE_LENGTH = 12
MAX_PASSPHRASE_LENGTH = 256
MAX_BACKUP_BYTES = 16 * 1024 * 1024
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
TIME_COST = 3
MEMORY_COST_KIB = 65536
PARALLELISM = 4


class BackupDecryptError(ValueError):
    pass


def encrypt_backup(
    payload: bytes, passphrase: str, *, salt: bytes, nonce: bytes
) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError("Passphrase must be at least 12 characters.")
    if len(passphrase) > MAX_PASSPHRASE_LENGTH:
        raise ValueError("Passphrase must be at most 256 characters.")
    if len(salt) != SALT_BYTES or len(nonce) != NONCE_BYTES:
        raise ValueError("Invalid backup salt or nonce length.")
    header = {
        "format": FORMAT,
        "version": VERSION,
        "kdf": "argon2id",
        "time_cost": TIME_COST,
        "memory_cost_kib": MEMORY_COST_KIB,
        "parallelism": PARALLELISM,
        "salt": _encode(salt),
        "nonce": _encode(nonce),
    }
    aad = _aad(header)
    ciphertext = AESGCM(_key(passphrase, salt)).encrypt(nonce, payload, aad)
    envelope = {**header, "ciphertext": _encode(ciphertext)}
    return json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode()


def decrypt_backup(blob: bytes, passphrase: str) -> bytes:
    if len(passphrase) > MAX_PASSPHRASE_LENGTH:
        raise BackupDecryptError("Backup could not be opened.")
    try:
        if len(blob) > MAX_BACKUP_BYTES:
            raise BackupDecryptError("Backup file is too large.")
        envelope = json.loads(blob.decode())
        if not isinstance(envelope, dict):
            raise BackupDecryptError("Backup file is not recognised.")
        header = _header(envelope)
        salt = _decode(header["salt"], SALT_BYTES)
        nonce = _decode(header["nonce"], NONCE_BYTES)
        ciphertext = _decode(envelope.get("ciphertext"), None)
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, ciphertext, _aad(header))
    except BackupDecryptError:
        raise
    except (
        InvalidTag,
        ValueError,
        TypeError,
        UnicodeDecodeError,
        RecursionError,
    ) as error:
        raise BackupDecryptError("Backup could not be opened.") from error


def _key(passphrase: str, salt: bytes) -> bytes:
    return hash_secret_raw(
        secret=passphrase.encode(),
        salt=salt,
        time_cost=TIME_COST,
        memory_cost=MEMORY_COST_KIB,
        parallelism=PARALLELISM,
        hash_len=KEY_BYTES,
        type=Type.ID,
    )


ENVELOPE_FIELDS = frozenset(
    {
        "format",
        "version",
        "kdf",
        "time_cost",
        "memory_cost_kib",
        "parallelism",
        "salt",
        "nonce",
        "ciphertext",
    }
)


def _header(envelope: dict[str, object]) -> dict[str, object]:
    if set(envelope) != ENVELOPE_FIELDS:
        raise BackupDecryptError("Backup file is not recognised.")
    if type(envelope.get("version")) is not int:
        raise BackupDecryptError("Backup file is not recognised.")
    header = {
        "format": envelope.get("format"),
        "version": envelope.get("version"),
        "kdf": envelope.get("kdf"),
        "time_cost": envelope.get("time_cost"),
        "memory_cost_kib": envelope.get("memory_cost_kib"),
        "parallelism": envelope.get("parallelism"),
        "salt": envelope.get("salt"),
        "nonce": envelope.get("nonce"),
    }
    expected = (FORMAT, VERSION, "argon2id", TIME_COST, MEMORY_COST_KIB, PARALLELISM)
    actual = tuple(
        header[key]
        for key in (
            "format",
            "version",
            "kdf",
            "time_cost",
            "memory_cost_kib",
            "parallelism",
        )
    )
    if actual != expected:
        raise BackupDecryptError("Backup file is not recognised.")
    return header


def _aad(header: dict[str, object]) -> bytes:
    return json.dumps(header, separators=(",", ":"), sort_keys=True).encode()


def _encode(value: bytes) -> str:
    return base64.b64encode(value).decode()


def _decode(value: object, expected_length: int | None) -> bytes:
    if not isinstance(value, str):
        raise BackupDecryptError("Backup file is not recognised.")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise BackupDecryptError("Backup file is not recognised.") from error
    if expected_length is not None and len(decoded) != expected_length:
        raise BackupDecryptError("Backup file is not recognised.")
    return decoded
