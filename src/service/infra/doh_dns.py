import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from mailer.infra.system.http_client import http_request
from service.domain.ports import DnsResolver, TxtLookup
from service.infra.adapters import HTTP_TIMEOUT_SECONDS, TXT_RECORD_TYPE, UdpDnsResolver

DOH_ENDPOINTS = (
    ("google", "https://dns.google/resolve?name={name}&type=TXT"),
    ("cloudflare", "https://cloudflare-dns.com/dns-query?name={name}&type=TXT"),
)
DOH_MAX_BYTES = 65536
DohTransport = Callable[[str], "dict[str, object] | None"]


@dataclass(frozen=True)
class DohDnsResolver:
    transport: DohTransport = field(default_factory=lambda: fetch_doh_json)
    udp: DnsResolver = field(default_factory=UdpDnsResolver)

    def txt_lookup(self, name: str) -> TxtLookup:
        results = [
            self.provider_lookup(label, endpoint, name)
            for label, endpoint in DOH_ENDPOINTS
        ]
        records = tuple(
            dict.fromkeys(record for found, _ in results for record in found)
        )
        outcomes = [outcome for _, outcome in results]
        if records or any("=error" not in outcome for outcome in outcomes):
            return TxtLookup(records, False, " ".join(outcomes))
        return self.udp_fallback(name, outcomes)

    def udp_fallback(self, name: str, outcomes: list[str]) -> TxtLookup:
        udp = self.udp.txt_lookup(name)
        state = "error" if udp.lookup_failed else "found" if udp.records else "empty"
        return TxtLookup(
            udp.records, udp.lookup_failed, " ".join([*outcomes, f"udp={state}"])
        )

    def provider_lookup(
        self, label: str, endpoint: str, name: str
    ) -> tuple[tuple[str, ...], str]:
        payload = self.transport(endpoint.format(name=name))
        if payload is None or not doh_status_ok(payload):
            return (), f"{label}=error"
        found = parse_doh_txt_response(payload, name)
        return found, f"{label}={'found' if found else 'empty'}"


def doh_status_ok(payload: dict[str, object]) -> bool:
    return payload.get("Status") in (0, 3)


def fetch_doh_json(url: str) -> dict[str, object] | None:
    request = http_request(url, headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            parsed: object = json.loads(resp.read(DOH_MAX_BYTES).decode())
    except (urllib.error.URLError, OSError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_doh_txt_response(
    payload: dict[str, object], expected_name: str
) -> tuple[str, ...]:
    answers = payload.get("Answer")
    if not isinstance(answers, list):
        return ()
    records = [
        value
        for answer in answers
        if (value := doh_answer_value(answer, expected_name))
    ]
    return tuple(records)


def doh_answer_value(answer: object, expected_name: str) -> str:
    if not isinstance(answer, dict):
        return ""
    name = answer.get("name")
    data = answer.get("data")
    if answer.get("type") != TXT_RECORD_TYPE:
        return ""
    if not isinstance(name, str) or not isinstance(data, str):
        return ""
    if name.rstrip(".").lower() != expected_name.rstrip(".").lower():
        return ""
    return unquote_txt_data(data)


def unquote_txt_data(data: str) -> str:
    parts = re.findall(r'"([^"]*)"', data)
    return "".join(parts) if parts else data.strip()
