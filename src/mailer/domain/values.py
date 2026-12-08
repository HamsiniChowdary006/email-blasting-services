from dataclasses import dataclass
from enum import Enum
from typing import NewType

from mailer.domain.errors import Err, Ok, Result

UserId = NewType("UserId", int)
OtpChallengeId = NewType("OtpChallengeId", int)
CampaignId = NewType("CampaignId", int)
RecipientId = NewType("RecipientId", int)
SendAttemptId = NewType("SendAttemptId", int)
ProviderMessageId = NewType("ProviderMessageId", str)
SnsMessageId = NewType("SnsMessageId", str)
SessionIdHash = NewType("SessionIdHash", str)

MAX_EMAIL_LENGTH = 254
MAX_EMAIL_LOCAL_LENGTH = 64
MIN_DOMAIN_LABELS = 2
MAX_DOMAIN_LABEL_LENGTH = 63
FIRST_PRINTABLE_ASCII = 0x21
DELETE_CHARACTER = 0x7F


class EmailRejection(Enum):
    EMPTY = "empty"
    TOO_LONG = "too_long"
    MISSING_AT = "missing_at"
    MULTIPLE_AT = "multiple_at"
    BAD_LOCAL = "bad_local"
    BAD_DOMAIN = "bad_domain"
    NON_ASCII = "non_ascii"
    CONTROL_CHARACTERS = "control_characters"


@dataclass(frozen=True)
class EmailAddress:
    value: str

    def __str__(self) -> str:
        return self.value


def masked_email(address: EmailAddress) -> str:
    local_part, _separator, domain = address.value.partition("@")
    visible = local_part[:1] if local_part else ""
    return f"{visible}***@{domain}"


def email_address(raw_value: str) -> Result[EmailAddress, EmailRejection]:
    value = raw_value.strip()
    if has_header_injection_characters(raw_value) or has_control_characters(value):
        return Err(EmailRejection.CONTROL_CHARACTERS)
    rejection = email_rejection(value)
    if rejection is not None:
        return Err(rejection)
    return Ok(EmailAddress(value.lower()))


def email_rejection(value: str) -> EmailRejection | None:
    at_count = value.count("@")
    local_part, separator, domain = value.partition("@")
    checks = (
        (EmailRejection.EMPTY, not value),
        (EmailRejection.NON_ASCII, not value.isascii()),
        (EmailRejection.TOO_LONG, len(value) > MAX_EMAIL_LENGTH),
        (EmailRejection.MISSING_AT, at_count == 0),
        (EmailRejection.MULTIPLE_AT, at_count > 1),
        (
            EmailRejection.BAD_LOCAL,
            bool(separator) and not valid_local_part(local_part),
        ),
        (EmailRejection.BAD_DOMAIN, bool(separator) and not valid_domain(domain)),
    )
    return next((rejection for rejection, rejected in checks if rejected), None)


def has_control_characters(value: str) -> bool:
    return any(
        ord(character) < FIRST_PRINTABLE_ASCII or ord(character) == DELETE_CHARACTER
        for character in value
    )


def has_header_injection_characters(value: str) -> bool:
    return "\r" in value or "\n" in value


def valid_local_part(local_part: str) -> bool:
    allowed = "!#$%&'*+/=?^_`{|}~-"
    return (
        bool(local_part)
        and len(local_part) <= MAX_EMAIL_LOCAL_LENGTH
        and not local_part.startswith(".")
        and not local_part.endswith(".")
        and ".." not in local_part
        and all(
            character.isalnum() or character in allowed or character == "."
            for character in local_part
        )
    )


def valid_domain(domain: str) -> bool:
    labels = domain.split(".")
    return (
        len(labels) >= MIN_DOMAIN_LABELS
        and all(valid_domain_label(label) for label in labels)
        and not labels[-1].isdigit()
    )


def valid_domain_label(label: str) -> bool:
    return (
        bool(label)
        and len(label) <= MAX_DOMAIN_LABEL_LENGTH
        and not label.startswith("-")
        and not label.endswith("-")
        and all(character.isalnum() or character == "-" for character in label)
    )
