import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from mailer.domain.errors import Err, Ok, Result
from service.domain.records import AccountId, LicenseClaims

MAX_LICENSE_LIFETIME = timedelta(hours=48)
DEFAULT_LICENSE_LIFETIME = timedelta(hours=48)
TOKEN_PARTS = 3
HEADER = {"alg": "EdDSA", "typ": "JWT"}
MAX_TOKEN_LENGTH = 4096
MIN_TIMESTAMP = 0
MAX_TIMESTAMP = 4102444800
MAX_SUBJECT_LENGTH = 19
MAX_DOMAIN_LENGTH = 253
MAX_TOKEN_ID_LENGTH = 128


def signing_key(secret: bytes) -> Ed25519PrivateKey:
    seed = hashlib.sha256(b"account-service:license-signing:" + secret).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def public_key_bytes(secret: bytes) -> bytes:
    return (
        signing_key(secret)
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )


def issue_license(secret: bytes, claims: LicenseClaims) -> Result[str, str]:
    lifetime = claims.expires_at - claims.issued_at
    if lifetime <= timedelta(0) or lifetime > MAX_LICENSE_LIFETIME:
        return Err("license_lifetime_out_of_range")
    header = encode(json.dumps(HEADER, sort_keys=True).encode())
    payload = encode(json.dumps(payload_for(claims), sort_keys=True).encode())
    signing_input = f"{header}.{payload}"
    signature = signing_key(secret).sign(signing_input.encode())
    return Ok(f"{signing_input}.{encode(signature)}")


def payload_for(claims: LicenseClaims) -> dict[str, object]:
    return {
        "sub": str(int(claims.account_id)),
        "domain": claims.sending_domain,
        "iat": int(claims.issued_at.timestamp()),
        "exp": int(claims.expires_at.timestamp()),
        "jti": claims.token_id,
    }


def verify_license(
    secret: bytes, token: str, now: datetime
) -> Result[LicenseClaims, str]:
    return verify_with_public_key(public_key_bytes(secret), token, now)


def verify_with_public_key(
    public_key: bytes, token: str, now: datetime
) -> Result[LicenseClaims, str]:
    if len(token) > MAX_TOKEN_LENGTH:
        return Err("malformed_token")
    parts = token.split(".")
    if len(parts) != TOKEN_PARTS:
        return Err("malformed_token")
    header, payload, signature = parts
    if not valid_signature(public_key, f"{header}.{payload}", signature):
        return Err("bad_signature")
    claims = decode_claims(payload)
    if claims is None:
        return Err("malformed_payload")
    problem = claims_problem(claims, now)
    return Err(problem) if problem else Ok(claims)


def valid_signature(public_key: bytes, signing_input: str, signature: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(public_key)
        key.verify(decode(signature), signing_input.encode())
    except (InvalidSignature, ValueError):
        return False
    return True


def claims_problem(claims: LicenseClaims, now: datetime) -> str:
    if claims.expires_at - claims.issued_at > MAX_LICENSE_LIFETIME:
        return "license_lifetime_out_of_range"
    if now >= claims.expires_at:
        return "license_expired"
    if now < claims.issued_at:
        return "license_not_yet_valid"
    return ""


def decode_claims(body: str) -> LicenseClaims | None:
    try:
        parsed: object = json.loads(decode(body))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    return claims_from(parsed)


def claims_from(parsed: dict[str, object]) -> LicenseClaims | None:
    subject = parsed.get("sub")
    domain = parsed.get("domain")
    issued = parsed.get("iat")
    expires = parsed.get("exp")
    token_id = parsed.get("jti")
    if not isinstance(subject, str) or not isinstance(domain, str):
        return None
    if not isinstance(token_id, str):
        return None
    if isinstance(issued, bool) or not isinstance(issued, int):
        return None
    if isinstance(expires, bool) or not isinstance(expires, int):
        return None
    if not claims_within_bounds(subject, domain, token_id, issued, expires):
        return None
    return LicenseClaims(
        AccountId(int(subject)),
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


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)
