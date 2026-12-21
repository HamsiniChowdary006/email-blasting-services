from dataclasses import dataclass
from enum import Enum

from mailer.domain.protected_organizations import (
    PROTECTED_ORGANIZATIONS,
    ProtectedOrganization,
)
from mailer.domain.text_normalization import (
    FieldText,
    collapsed_token,
    field_text,
)
from mailer.domain.text_normalization import (
    normalize_for_screening as normalize_for_screening,
)
from mailer.domain.values import EmailAddress

FILLER_WORDS = frozenset(
    {
        "official",
        "support",
        "alert",
        "alerts",
        "team",
        "india",
        "bank",
        "secure",
        "security",
        "account",
        "accounts",
        "care",
        "help",
        "helpdesk",
        "service",
        "services",
        "notice",
        "update",
        "updates",
        "online",
        "customer",
        "verify",
        "login",
        "app",
        "pay",
        "dept",
        "department",
        "govt",
        "government",
    }
)
STRONG_CONTEXT = frozenset(
    {
        "verify",
        "verification",
        "suspended",
        "suspension",
        "blocked",
        "frozen",
        "urgent",
        "urgently",
        "otp",
        "password",
        "passcode",
        "login",
        "kyc",
        "refund",
        "refunds",
        "prize",
        "deactivated",
        "deactivate",
        "unauthorized",
        "unauthorised",
        "expires",
        "expiring",
        "locked",
        "click",
        "alert",
        "alerts",
        "official",
        "support",
        "security",
    }
)
SUBJECT_CONTEXT = STRONG_CONTEXT | FILLER_WORDS | {"order", "delivery", "billing"}
BODY_CONTEXT_WINDOW = 10
SUBJECT_CONTEXT_WINDOW = 3
MIN_SQUASHED_ALIAS = 5
MAX_DIGIT_REMAINDER = 3


class ScreeningField(Enum):
    DISPLAY_NAME = "display_name"
    SENDER_ADDRESS = "sender_address"
    SUBJECT = "subject"
    BODY = "body"


class ViolationKind(Enum):
    PROTECTED_ORGANIZATION = "protected_organization"
    SENDER_DOMAIN_MISMATCH = "sender_domain_mismatch"


@dataclass(frozen=True)
class ScreeningIdentity:
    display_name: str
    sender_address: EmailAddress
    verified_domain: str


@dataclass(frozen=True)
class ScreeningRequest:
    identity: ScreeningIdentity
    subject: str
    body: str


@dataclass(frozen=True)
class ScreeningViolation:
    field: ScreeningField
    kind: ViolationKind
    organization: str = ""


@dataclass(frozen=True)
class AliasMatch:
    position: int
    end: int


def normalized_domain(raw_domain: str) -> str:
    domain = raw_domain.strip().casefold().rstrip(".")
    return domain.removeprefix("www.")


def domain_within(domain: str, parent: str) -> bool:
    return bool(domain) and (domain == parent or domain.endswith("." + parent))


def sender_domain(address: EmailAddress) -> str:
    return normalized_domain(address.value.partition("@")[2])


def organization_exempt(
    organization: ProtectedOrganization, verified_domain: str
) -> bool:
    return any(
        domain_within(verified_domain, normalized_domain(domain))
        for domain in organization.domains
    )


def sequence_match(
    tokens: tuple[str, ...], alias_tokens: tuple[str, ...]
) -> AliasMatch | None:
    width = len(alias_tokens)
    for index in range(len(tokens) - width + 1):
        if tokens[index : index + width] == alias_tokens:
            return AliasMatch(index, index + width - 1)
    return None


def joined_match(tokens: tuple[str, ...], alias: str) -> AliasMatch | None:
    for index in range(len(tokens)):
        joined = ""
        for offset, token in enumerate(tokens[index:]):
            joined += token
            if joined == alias and token != alias:
                return AliasMatch(index, index + offset)
            if len(joined) >= len(alias):
                break
    return None


def affixed_match(tokens: tuple[str, ...], alias: str) -> AliasMatch | None:
    for index, token in enumerate(tokens):
        if token == alias or len(token) <= len(alias):
            continue
        remainders = []
        if token.startswith(alias):
            remainders.append(token[len(alias) :])
        if token.endswith(alias):
            remainders.append(token[: -len(alias)])
        if any(filler_remainder(remainder) for remainder in remainders):
            return AliasMatch(index, index)
    return None


def filler_remainder(remainder: str) -> bool:
    if remainder in FILLER_WORDS:
        return True
    return len(remainder) <= MAX_DIGIT_REMAINDER and any(
        character.isdigit() for character in remainder
    )


def squashed_match(tokens: tuple[str, ...], alias: str) -> AliasMatch | None:
    if len(alias) < MIN_SQUASHED_ALIAS:
        return None
    offset = "".join(tokens).find(alias)
    if offset < 0:
        return None
    return AliasMatch(
        token_at_offset(tokens, offset),
        token_at_offset(tokens, offset + len(alias) - 1),
    )


def token_at_offset(tokens: tuple[str, ...], offset: int) -> int:
    covered = 0
    for index, token in enumerate(tokens):
        if covered + len(token) > offset:
            return index
        covered += len(token)
    return len(tokens) - 1


def alias_match(alias: str, field: FieldText) -> AliasMatch | None:
    alias_tokens = tuple(normalize_for_screening(alias).split())
    if not alias_tokens:
        return None
    collapsed_alias = tuple(collapsed_token(token) for token in alias_tokens)
    squashed_alias = "".join(alias_tokens)
    candidates = (
        sequence_match(field.tokens, alias_tokens),
        sequence_match(field.collapsed, collapsed_alias),
        sequence_match(field.alternate, alias_tokens),
        joined_match(field.tokens, squashed_alias),
        joined_match(field.alternate, squashed_alias),
        affixed_match(field.tokens, squashed_alias),
        squashed_match(field.tokens, squashed_alias),
        squashed_match(field.alternate, squashed_alias),
        squashed_match(field.collapsed, "".join(collapsed_alias)),
    )
    found = [match for match in candidates if match is not None]
    return min(found, key=lambda match: match.position) if found else None


def has_context(
    field: FieldText, match: AliasMatch, window: int, context: frozenset[str]
) -> bool:
    nearby = field.tokens[max(0, match.position - window) : match.end + window + 1]
    return any(token in context for token in nearby)


def field_violations(
    field: ScreeningField,
    text: str,
    verified_domain: str,
    organizations: tuple[ProtectedOrganization, ...],
) -> tuple[ScreeningViolation, ...]:
    parsed = field_text(text)
    violations = []
    for organization in organizations:
        if organization_exempt(organization, verified_domain):
            continue
        if organization_matches(field, organization, parsed):
            violations.append(
                ScreeningViolation(
                    field,
                    ViolationKind.PROTECTED_ORGANIZATION,
                    organization.name,
                )
            )
    return tuple(violations)


def organization_matches(
    field: ScreeningField,
    organization: ProtectedOrganization,
    parsed: FieldText,
) -> bool:
    for alias in organization.aliases:
        match = alias_match(alias, parsed)
        if match is None:
            continue
        if alias_is_blocking(field, organization, alias, parsed, match):
            return True
    return False


def alias_is_blocking(
    field: ScreeningField,
    organization: ProtectedOrganization,
    alias: str,
    parsed: FieldText,
    match: AliasMatch,
) -> bool:
    if field in (ScreeningField.DISPLAY_NAME, ScreeningField.SENDER_ADDRESS):
        return True
    if field is ScreeningField.BODY:
        return has_context(parsed, match, BODY_CONTEXT_WINDOW, STRONG_CONTEXT)
    if alias in organization.generic_aliases:
        return has_context(parsed, match, SUBJECT_CONTEXT_WINDOW, SUBJECT_CONTEXT)
    return True


def sender_violations(
    identity: ScreeningIdentity,
    verified_domain: str,
    organizations: tuple[ProtectedOrganization, ...],
) -> tuple[ScreeningViolation, ...]:
    local_part = identity.sender_address.value.partition("@")[0]
    violations = list(
        field_violations(
            ScreeningField.SENDER_ADDRESS,
            local_part,
            verified_domain,
            organizations,
        )
    )
    if not domain_within(sender_domain(identity.sender_address), verified_domain):
        violations.append(
            ScreeningViolation(
                ScreeningField.SENDER_ADDRESS,
                ViolationKind.SENDER_DOMAIN_MISMATCH,
            )
        )
    return tuple(violations)


def screen_template_text(
    subject: str,
    body: str,
    verified_domain: str,
    organizations: tuple[ProtectedOrganization, ...] = PROTECTED_ORGANIZATIONS,
) -> tuple[ScreeningViolation, ...]:
    domain = normalized_domain(verified_domain)
    parts = (
        field_violations(ScreeningField.SUBJECT, subject, domain, organizations),
        field_violations(ScreeningField.BODY, body, domain, organizations),
    )
    return tuple(violation for part in parts for violation in part)


def screen_message(
    request: ScreeningRequest,
    organizations: tuple[ProtectedOrganization, ...] = PROTECTED_ORGANIZATIONS,
) -> tuple[ScreeningViolation, ...]:
    verified_domain = normalized_domain(request.identity.verified_domain)
    identity_parts = (
        field_violations(
            ScreeningField.DISPLAY_NAME,
            request.identity.display_name,
            verified_domain,
            organizations,
        ),
        sender_violations(request.identity, verified_domain, organizations),
    )
    identity_violations = tuple(
        violation for part in identity_parts for violation in part
    )
    return identity_violations + screen_template_text(
        request.subject, request.body, verified_domain, organizations
    )


def spaced_address(value: str) -> str:
    return value.replace("@", " ").replace(".", " ").replace("-", " ").replace("_", " ")


def identity_field_violations(
    identity: ScreeningIdentity,
    business_name: str,
    reply_to_address: str,
) -> tuple[tuple[str, ScreeningViolation], ...]:
    domain = normalized_domain(identity.verified_domain)
    checked = (
        ("business_name", ScreeningField.DISPLAY_NAME, business_name),
        ("from_name", ScreeningField.DISPLAY_NAME, identity.display_name),
        (
            "reply_to_address",
            ScreeningField.SENDER_ADDRESS,
            spaced_address(reply_to_address),
        ),
        (
            "from_address",
            ScreeningField.SENDER_ADDRESS,
            spaced_address(identity.sender_address.value),
        ),
    )
    found: list[tuple[str, ScreeningViolation]] = []
    for field_name, screening_field, text in checked:
        for violation in field_violations(
            screening_field, text, domain, PROTECTED_ORGANIZATIONS
        ):
            found.append((field_name, violation))
    for violation in sender_violations(identity, domain, PROTECTED_ORGANIZATIONS):
        found.append(("from_address", violation))
    return tuple(found)
