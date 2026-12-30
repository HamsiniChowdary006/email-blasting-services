import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable, Mapping

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import Clock
from mailer.infra.system.http_client import http_request
from service.domain.identity import (
    IdentityCheckRequest,
    IdentityOutcome,
    IdentityProviderError,
    StartedIdentitySession,
)
from service.domain.identity_decision import outcome_from_decision, text_value

DIDIT_BASE_URL = "https://verification.didit.me"
HTTP_TIMEOUT_SECONDS = 15
SESSION_TTL_MINUTES = 60
HTTP_ERROR_MIN = 400

DiditTransport = Callable[[urllib.request.Request], tuple[int, bytes]]


@dataclass(frozen=True)
class DiditSettings:
    api_key: str = field(repr=False)
    workflow_id: str
    callback_url: str = ""


def https_transport(request: urllib.request.Request) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        return int(error.code), error.read()


class DiditIdentityProvider:
    def __init__(
        self,
        settings: DiditSettings,
        clock: Clock,
        transport: DiditTransport = https_transport,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.transport = transport

    def start_session(
        self, request: IdentityCheckRequest
    ) -> Result[StartedIdentitySession, IdentityProviderError]:
        payload: dict[str, object] = {
            "workflow_id": self.settings.workflow_id,
            "vendor_data": str(int(request.account_id)),
        }
        if self.settings.callback_url:
            payload["callback"] = self.settings.callback_url
        result = self._call("POST", "/v3/session/", payload)
        if isinstance(result, Err):
            return result
        session_id = text_value(result.value, "session_id")
        start_url = text_value(result.value, "url") or text_value(
            result.value, "session_url"
        )
        if not session_id or not start_url:
            return Err(provider_error("didit_bad_response"))
        expires = self.clock.now() + timedelta(minutes=SESSION_TTL_MINUTES)
        return Ok(StartedIdentitySession(session_id, start_url, expires))

    def fetch_outcome(
        self, provider_session_id: str, expected_name: str = ""
    ) -> Result[IdentityOutcome | None, IdentityProviderError]:
        quoted = urllib.parse.quote(provider_session_id, safe="")
        result = self._call("GET", f"/v3/session/{quoted}/decision/", None)
        if isinstance(result, Err):
            return result
        return Ok(
            outcome_from_decision(
                provider_session_id,
                text_value(result.value, "status"),
                decision_map(result.value),
                expected_name,
                self.clock.now(),
            )
        )

    def _call(
        self, method: str, path: str, payload: Mapping[str, object] | None
    ) -> Result[dict[str, object], IdentityProviderError]:
        request = http_request(
            DIDIT_BASE_URL + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            method=method,
            headers={
                "x-api-key": self.settings.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            status, raw = self.transport(request)
        except (urllib.error.URLError, OSError, ValueError):
            return Err(provider_error("didit_unreachable"))
        if status >= HTTP_ERROR_MIN:
            return Err(provider_error(f"didit_http_{status}"))
        parsed = parse_object(raw)
        if parsed is None:
            return Err(provider_error("didit_bad_response"))
        return Ok(parsed)


def decision_map(payload: Mapping[str, object]) -> Mapping[str, object]:
    decision = payload.get("decision")
    if isinstance(decision, dict):
        return decision
    return payload


def parse_object(raw: bytes) -> dict[str, object] | None:
    try:
        parsed: object = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    result: dict[str, object] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            return None
        result[key] = value
    return result


def provider_error(code: str) -> IdentityProviderError:
    return IdentityProviderError(code, "Identity provider request failed.")
