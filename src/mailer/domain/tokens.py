import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass
from enum import Enum

from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.values import CampaignId, EmailAddress, email_address

MAX_TOKEN_LENGTH = 512
TOKEN_PART_COUNT = 2
TOKEN_SEPARATOR = "."


class TokenRejection(Enum):
    MALFORMED = "malformed"
    BAD_SIGNATURE = "bad_signature"
    BAD_PAYLOAD = "bad_payload"


@dataclass(frozen=True)
class TokenSubject:
    email: EmailAddress
    campaign_id: CampaignId


def make_unsubscribe_token(
    email: EmailAddress, campaign_id: CampaignId, secret: bytes
) -> str:
    require_secret(secret)
    payload = f"{int(campaign_id)}:{email.value}".encode()
    return f"{encode_part(payload)}.{encode_part(sign(payload, secret))}"


def verify_unsubscribe_token(
    token: str, secret: bytes
) -> Result[TokenSubject, TokenRejection]:
    require_secret(secret)
    parts = decoded_parts(token)
    if parts is None:
        return Err(TokenRejection.MALFORMED)
    payload, tag = parts
    if not hmac.compare_digest(tag, sign(payload, secret)):
        return Err(TokenRejection.BAD_SIGNATURE)
    return parse_payload(payload)


def require_secret(secret: bytes) -> None:
    if not secret:
        raise ProgrammerError("Unsubscribe secret must not be empty.")


def sign(payload: bytes, secret: bytes) -> bytes:
    return hmac.new(secret, payload, hashlib.sha256).digest()


def encode_part(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def decoded_parts(token: str) -> tuple[bytes, bytes] | None:
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    pieces = token.split(TOKEN_SEPARATOR)
    if len(pieces) != TOKEN_PART_COUNT or not all(pieces):
        return None
    try:
        return decode_part(pieces[0]), decode_part(pieces[1])
    except (ValueError, binascii.Error):
        return None


def decode_part(part: str) -> bytes:
    padding = "=" * (-len(part) % 4)
    return base64.urlsafe_b64decode(part + padding)


def parse_payload(payload: bytes) -> Result[TokenSubject, TokenRejection]:
    try:
        text = payload.decode()
    except UnicodeDecodeError:
        return Err(TokenRejection.BAD_PAYLOAD)
    campaign_text, separator, email_text = text.partition(":")
    if not separator or not campaign_text.isdigit() or int(campaign_text) <= 0:
        return Err(TokenRejection.BAD_PAYLOAD)
    address_result = email_address(email_text)
    if isinstance(address_result, Err) or address_result.value.value != email_text:
        return Err(TokenRejection.BAD_PAYLOAD)
    return Ok(TokenSubject(address_result.value, CampaignId(int(campaign_text))))


def unsubscribe_url(public_base_url: str, token: str) -> str:
    return f"{public_base_url.rstrip('/')}/unsubscribe/{token}"
