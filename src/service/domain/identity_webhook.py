import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping

from mailer.domain.errors import Err, Ok, Result
from service.domain.identity import IdentityOutcome
from service.domain.identity_decision import outcome_from_decision, text_value

TIMESTAMP_TOLERANCE_SECONDS = 300
CANONICAL_HEADERS = ("x-signature-v2", "x-signature-v2-previous")
RAW_HEADERS = ("x-signature", "x-signature-previous")


@dataclass(frozen=True)
class WebhookEvent:
    event_id: str
    session_id: str
    status: str
    webhook_type: str
    payload: dict[str, object] = field(repr=False)


def verify_webhook_signature(
    secret: str,
    raw_body: bytes,
    headers: Mapping[str, str],
    now: datetime,
) -> Result[WebhookEvent, str]:
    lowered = {name.lower(): value for name, value in headers.items()}
    if not timestamp_fresh(lowered.get("x-timestamp", ""), now):
        return Err("stale_timestamp")
    payload = parse_payload(raw_body)
    if payload is None:
        return Err("bad_json")
    if not signature_matches(secret, raw_body, payload, lowered):
        return Err("bad_signature")
    event_id = text_value(payload, "event_id")
    webhook_type = text_value(payload, "webhook_type")
    if not event_id or not webhook_type:
        return Err("missing_fields")
    return Ok(
        WebhookEvent(
            event_id,
            text_value(payload, "session_id"),
            text_value(payload, "status"),
            webhook_type,
            payload,
        )
    )


def timestamp_fresh(raw: str, now: datetime) -> bool:
    try:
        timestamp = int(raw)
    except ValueError:
        return False
    return abs(int(now.timestamp()) - timestamp) <= TIMESTAMP_TOLERANCE_SECONDS


def parse_payload(raw_body: bytes) -> dict[str, object] | None:
    try:
        parsed: object = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    payload: dict[str, object] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            return None
        payload[key] = value
    return payload


def signature_matches(
    secret: str,
    raw_body: bytes,
    payload: Mapping[str, object],
    headers: Mapping[str, str],
) -> bool:
    canonical = canonical_json(payload)
    checks = [(headers.get(name, ""), canonical) for name in CANONICAL_HEADERS]
    checks.extend((headers.get(name, ""), raw_body) for name in RAW_HEADERS)
    return any(
        supplied and hmac.compare_digest(sign(secret, body), supplied)
        for supplied, body in checks
    )


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def canonical_json(payload: Mapping[str, object]) -> bytes:
    return json.dumps(
        processed(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def processed(value: object) -> object:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: processed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [processed(item) for item in value]
    return value


def parse_webhook_event(
    event: WebhookEvent, expected_name: str, decided_at: datetime
) -> IdentityOutcome | None:
    if event.webhook_type != "status.updated" or not event.session_id:
        return None
    decision = event.payload.get("decision")
    decision_map = decision if isinstance(decision, dict) else {}
    return outcome_from_decision(
        event.session_id, event.status, decision_map, expected_name, decided_at
    )
