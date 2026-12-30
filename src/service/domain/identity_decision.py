import hashlib
import re
from datetime import datetime
from typing import Mapping

from service.domain.identity import (
    IdentityDecision,
    IdentityDocumentType,
    IdentityNameMatch,
    IdentityOutcome,
)

MIN_NAME_TOKENS = 2
DECISION_BY_STATUS = {
    "Approved": IdentityDecision.PASSED,
    "Declined": IdentityDecision.FAILED,
    "In Review": IdentityDecision.IN_REVIEW,
    "Expired": IdentityDecision.EXPIRED,
    "Abandoned": IdentityDecision.EXPIRED,
    "Kyc Expired": IdentityDecision.EXPIRED,
}
DOCUMENT_TYPES = {
    "passport": IdentityDocumentType.PASSPORT,
    "id_card": IdentityDocumentType.NATIONAL_ID,
    "national_id": IdentityDocumentType.NATIONAL_ID,
    "identity_card": IdentityDocumentType.NATIONAL_ID,
    "driving_license": IdentityDocumentType.DRIVING_LICENCE,
    "driving_licence": IdentityDocumentType.DRIVING_LICENCE,
    "driver_license": IdentityDocumentType.DRIVING_LICENCE,
    "residence_permit": IdentityDocumentType.RESIDENCE_PERMIT,
}
FEATURE_ARRAYS = (
    "id_verifications",
    "liveness_checks",
    "face_matches",
    "aml_screenings",
    "poa_verifications",
    "phone_verifications",
    "email_verifications",
    "ip_analyses",
    "database_validations",
)
MAX_FAILURE_REASONS = 20
REASON_PATTERN = re.compile(r"[^A-Z0-9_]")


def outcome_from_decision(
    session_id: str,
    status: str,
    decision: Mapping[str, object],
    expected_name: str,
    decided_at: datetime,
) -> IdentityOutcome | None:
    mapped = DECISION_BY_STATUS.get(status)
    if mapped is None:
        return None
    document = first_document(decision)
    reasons = failure_reasons(decision, mapped)
    return IdentityOutcome(
        session_id,
        mapped,
        document_type(document),
        name_match(document, expected_name),
        decided_at,
        reasons,
        is_duplicate(reasons),
        identity_fingerprint(document),
    )


def first_document(decision: Mapping[str, object]) -> Mapping[str, object]:
    items = list_value(decision.get("id_verifications"))
    for item in items:
        if isinstance(item, dict):
            return item
    return {}


def document_type(
    document: Mapping[str, object],
) -> IdentityDocumentType | None:
    raw = text_value(document, "document_type") or text_value(document, "type")
    if not raw:
        return None
    normalized = raw.strip().lower().replace("-", "_").replace(" ", "_")
    return DOCUMENT_TYPES.get(normalized, IdentityDocumentType.UNKNOWN)


def name_match(
    document: Mapping[str, object], expected_name: str
) -> IdentityNameMatch | None:
    if not document:
        return None
    document_tokens = name_tokens(document_name(document))
    expected_tokens = name_tokens(expected_name)
    if not document_tokens or not expected_tokens:
        return IdentityNameMatch.UNKNOWN
    if len(document_tokens) < MIN_NAME_TOKENS or len(expected_tokens) < MIN_NAME_TOKENS:
        return IdentityNameMatch.UNKNOWN
    if document_tokens <= expected_tokens or expected_tokens <= document_tokens:
        return IdentityNameMatch.MATCH
    return IdentityNameMatch.MISMATCH


def document_name(document: Mapping[str, object]) -> str:
    full_name = text_value(document, "full_name")
    if full_name:
        return full_name
    parts = (
        text_value(document, "first_name"),
        text_value(document, "last_name"),
    )
    return " ".join(part for part in parts if part)


def name_tokens(name: str) -> frozenset[str]:
    cleaned = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    return frozenset(part for part in cleaned.split() if part)


def failure_reasons(
    decision: Mapping[str, object], mapped: IdentityDecision
) -> tuple[str, ...]:
    reasons: list[str] = []
    for feature in FEATURE_ARRAYS:
        for item in list_value(decision.get(feature)):
            if isinstance(item, dict):
                reasons.extend(warning_reasons(item))
    unique = tuple(dict.fromkeys(reasons))[:MAX_FAILURE_REASONS]
    if unique or mapped is IdentityDecision.PASSED:
        return unique
    if mapped is IdentityDecision.IN_REVIEW:
        return ("PROVIDER_REVIEW",)
    if mapped is IdentityDecision.EXPIRED:
        return ("PROVIDER_EXPIRED",)
    return ("PROVIDER_DECLINED",)


def warning_reasons(item: Mapping[str, object]) -> list[str]:
    reasons: list[str] = []
    for warning in list_value(item.get("warnings")):
        if isinstance(warning, dict):
            reason = clean_reason(text_value(warning, "risk"))
            if reason:
                reasons.append(reason)
    return reasons


def clean_reason(raw: str) -> str:
    return REASON_PATTERN.sub("", raw.strip().upper().replace("-", "_"))[:80]


def is_duplicate(reasons: tuple[str, ...]) -> bool:
    return any(
        "DUPLICATED" in reason or reason.endswith("IN_BLOCKLIST") for reason in reasons
    )


def identity_fingerprint(document: Mapping[str, object]) -> str | None:
    number = (
        text_value(document, "document_number")
        or text_value(document, "id_number")
        or text_value(document, "document_id_number")
    )
    normalized = re.sub(r"[^A-Z0-9]", "", number.upper())
    if not normalized:
        return None
    country = (
        text_value(document, "issuing_state")
        or text_value(document, "issuing_country")
        or text_value(document, "country")
    )
    material = f"{country.strip().upper()}:{normalized}"
    return hashlib.sha256(material.encode()).hexdigest()


def text_value(values: Mapping[str, object], name: str) -> str:
    value = values.get(name)
    return value if isinstance(value, str) else ""


def list_value(value: object) -> list[object]:
    return value if isinstance(value, list) else []
