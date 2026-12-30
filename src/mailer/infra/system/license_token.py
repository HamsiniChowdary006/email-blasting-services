import base64
import json
from datetime import UTC, datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from mailer.domain.account import LicenseClaims, license_claims_problem
from mailer.domain.errors import Err, Ok, Result

TOKEN_PARTS = 3
ED25519_PUBLIC_KEY_BYTES = 32
ED25519_SIGNATURE_BYTES = 64
MAX_TOKEN_LENGTH = 4096
MIN_TIMESTAMP = 0
MAX_TIMESTAMP = 4102444800
MAX_SUBJECT_LENGTH = 19
MAX_DOMAIN_LENGTH = 253
MAX_TOKEN_ID_LENGTH = 128


class Ed25519LicenseVerifier:
    def verify(
        self, public_key: bytes, token: str, now: datetime
    ) -> Result[LicenseClaims, str]:
        if len(token) > MAX_TOKEN_LENGTH:
            return Err("malformed_token")
        parts = token.split(".")
        if len(parts) != TOKEN_PARTS:
            return Err("malformed_token")
        header, payload, signature = parts
        if not valid_header(header):
            return Err("malformed_token")
        if not valid_signature(public_key, f"{header}.{payload}", signature):
            return Err("bad_signature")
        claims = decode_claims(payload)
        if claims is None:
            return Err("malformed_payload")
        problem = license_claims_problem(claims, now)
        return Err(problem) if problem else Ok(claims)


def valid_header(header: str) -> bool:
    parsed = decode_json(header)
    return (
        isinstance(parsed, dict)
        and parsed.get("alg") == "EdDSA"
        and parsed.get("typ") == "JWT"
    )


def valid_signature(public_key: bytes, signing_input: str, signature: str) -> bool:
    if len(public_key) != ED25519_PUBLIC_KEY_BYTES:
        return False
    raw_signature = decode_base64(signature)
    if raw_signature is None or len(raw_signature) != ED25519_SIGNATURE_BYTES:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            raw_signature, signing_input.encode()
        )
    except (InvalidSignature, ValueError):
        return False
    return True


def decode_claims(payload: str) -> LicenseClaims | None:
    parsed = decode_json(payload)
    if not isinstance(parsed, dict):
        return None
    subject = text_field(parsed, "sub")
    domain = text_field(parsed, "domain")
    issued = int_field(parsed, "iat")
    expires = int_field(parsed, "exp")
    token_id = text_field(parsed, "jti")
    if issued is None or expires is None:
        return None
    if not claims_within_bounds(subject, domain, token_id, issued, expires):
        return None
    return LicenseClaims(
        int(subject),
        domain,
        datetime.fromtimestamp(issued, UTC),
        datetime.fromtimestamp(expires, UTC),
        token_id,
    )


def claims_within_bounds(
    subject: str, domain: str, token_id: str, issued: int, expires: int
) -> bool:
    return (
        subject.isdigit()
        and len(subject) <= MAX_SUBJECT_LENGTH
        and bool(domain)
        and len(domain) <= MAX_DOMAIN_LENGTH
        and bool(token_id)
        and len(token_id) <= MAX_TOKEN_ID_LENGTH
        and MIN_TIMESTAMP <= issued <= MAX_TIMESTAMP
        and MIN_TIMESTAMP <= expires <= MAX_TIMESTAMP
    )


def text_field(parsed: dict[str, object], name: str) -> str:
    value = parsed.get(name)
    return value if isinstance(value, str) else ""


def int_field(parsed: dict[str, object], name: str) -> int | None:
    value = parsed.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def decode_json(text: str) -> object:
    raw = decode_base64(text)
    if raw is None:
        return None
    try:
        parsed: object = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return parsed


def decode_base64(text: str) -> bytes | None:
    try:
        padding = "=" * (-len(text) % 4)
        return base64.urlsafe_b64decode(text + padding)
    except ValueError:
        return None


def encode_base64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")
