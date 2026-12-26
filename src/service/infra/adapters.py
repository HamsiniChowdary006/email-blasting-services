import json
import re
import secrets
import socket
import struct
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from mailer.domain.errors import Ok, Result, SendError
from mailer.infra.system.http_client import http_request
from service.domain.ports import DnsResolver, TxtLookup

DNS_SERVER = "8.8.8.8"
DNS_PORT = 53
DNS_TIMEOUT_SECONDS = 5
TXT_RECORD_TYPE = 16
HTTP_TIMEOUT_SECONDS = 5
DNS_HEADER_BYTES = 12
DNS_POINTER_MASK = 0xC0
HTTP_OK = 200
HTTP_SERVER_ERROR = 500
DNS_CLASS_IN = 1
DNS_RESPONSE_FLAG = 0x8000
DNS_RCODE_MASK = 0x000F
MAX_NAME_POINTER_JUMPS = 10
REGISTRABLE_LABELS = 2
MULTI_PART_SUFFIXES = frozenset(
    {
        "ac.in",
        "co.in",
        "firm.in",
        "gen.in",
        "gov.in",
        "ind.in",
        "net.in",
        "org.in",
        "res.in",
        "co.uk",
        "org.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.nz",
        "com.br",
        "co.jp",
        "com.sg",
        "com.hk",
        "co.za",
        "com.mx",
        "com.ar",
        "co.kr",
        "com.tw",
        "com.cn",
        "com.co",
        "co.id",
        "com.my",
        "com.ph",
        "com.vn",
        "com.pk",
        "com.bd",
        "com.np",
        "com.lk",
    }
)


@dataclass(frozen=True)
class SentOtp:
    email: str
    code: str


class FakeOtpMailer:
    def __init__(self) -> None:
        self.sent: list[SentOtp] = []

    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]:
        self.sent.append(SentOtp(email, code))
        return Ok(None)

    def dev_code(self, code: str) -> str | None:
        return None


class FakeDnsResolver:
    def __init__(self) -> None:
        self.records: dict[str, tuple[str, ...]] = {}
        self.lookup_failed = False

    def add(self, name: str, value: str) -> None:
        self.records[name] = (*self.records.get(name, ()), value)

    def txt_lookup(self, name: str) -> TxtLookup:
        return TxtLookup(self.records.get(name, ()), self.lookup_failed)


class UdpDnsResolver:
    def txt_lookup(self, name: str) -> TxtLookup:
        txid = secrets.randbelow(65536)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(DNS_TIMEOUT_SECONDS)
                sock.connect((DNS_SERVER, DNS_PORT))
                sock.send(build_txt_query(name, txid))
                data = sock.recv(4096)
        except OSError:
            return TxtLookup((), True)
        return TxtLookup(parse_txt_response(data, txid, name), False)


DOH_ENDPOINTS = (
    "https://dns.google/resolve?name={name}&type=TXT",
    "https://cloudflare-dns.com/dns-query?name={name}&type=TXT",
)
DOH_MAX_BYTES = 65536
DohTransport = Callable[[str], "dict[str, object] | None"]


@dataclass(frozen=True)
class DohDnsResolver:
    transport: DohTransport = field(default_factory=lambda: fetch_doh_json)
    udp: DnsResolver = field(default_factory=UdpDnsResolver)

    def txt_lookup(self, name: str) -> TxtLookup:
        for endpoint in DOH_ENDPOINTS:
            payload = self.transport(endpoint.format(name=name))
            if payload is not None and doh_status_ok(payload):
                return TxtLookup(parse_doh_txt_response(payload, name), False)
        return self.udp.txt_lookup(name)


def doh_status_ok(payload: dict[str, object]) -> bool:
    return payload.get("Status") in (0, 3)


def fetch_doh_json(url: str) -> dict[str, object] | None:
    request = http_request(url, headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            parsed: object = json.loads(resp.read(DOH_MAX_BYTES).decode())
    except (urllib.error.URLError, OSError, ValueError):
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


def build_txt_query(name: str, txid: int) -> bytes:
    header = struct.pack(">HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    labels = b"".join(
        bytes([len(part)]) + part.encode() for part in name.rstrip(".").split(".")
    )
    return header + labels + b"\x00" + struct.pack(">HH", TXT_RECORD_TYPE, DNS_CLASS_IN)


def parse_txt_response(
    data: bytes, expected_txid: int, expected_name: str
) -> tuple[str, ...]:
    if len(data) < DNS_HEADER_BYTES:
        return ()
    txid, flags, questions, answers = struct.unpack(">HHHH", data[:8])
    if txid != expected_txid or not flags & DNS_RESPONSE_FLAG:
        return ()
    if flags & DNS_RCODE_MASK or questions != 1:
        return ()
    offset = validated_question_end(data, expected_name)
    if offset is None:
        return ()
    return read_answers(data, offset, answers, expected_name)


def validated_question_end(data: bytes, expected_name: str) -> int | None:
    decoded = decode_name(data, DNS_HEADER_BYTES)
    if decoded is None:
        return None
    name, offset = decoded
    if name.lower() != expected_name.rstrip(".").lower():
        return None
    if offset + 4 > len(data):
        return None
    qtype, qclass = struct.unpack(">HH", data[offset : offset + 4])
    if qtype != TXT_RECORD_TYPE or qclass != DNS_CLASS_IN:
        return None
    return offset + 4


def decode_name(data: bytes, offset: int) -> tuple[str, int] | None:
    labels: list[str] = []
    current = offset
    end: int | None = None
    for _jump in range(MAX_NAME_POINTER_JUMPS + 1):
        step = decode_name_step(data, current, labels)
        if step is None:
            return None
        current, finished, step_end = step
        if end is None:
            end = step_end
        if finished:
            return ".".join(labels), end if end is not None else current
    return None


def decode_name_step(
    data: bytes, current: int, labels: list[str]
) -> tuple[int, bool, int | None] | None:
    while current < len(data):
        length = data[current]
        if length == 0:
            return current + 1, True, None
        if length & DNS_POINTER_MASK == DNS_POINTER_MASK:
            if current + 1 >= len(data):
                return None
            pointer = ((length & 0x3F) << 8) | data[current + 1]
            return pointer, False, current + 2
        if length & DNS_POINTER_MASK or current + 1 + length > len(data):
            return None
        labels.append(data[current + 1 : current + 1 + length].decode(errors="replace"))
        current += 1 + length
    return None


def read_answers(
    data: bytes, offset: int, count: int, expected_name: str
) -> tuple[str, ...]:
    records: list[str] = []
    for _ in range(count):
        parsed = read_answer(data, offset, expected_name)
        if parsed is None:
            break
        value, offset = parsed
        if value:
            records.append(value)
    return tuple(records)


def read_answer(data: bytes, offset: int, expected_name: str) -> tuple[str, int] | None:
    decoded = decode_name(data, offset)
    if decoded is None:
        return None
    owner, name_end = decoded
    if name_end + 10 > len(data):
        return None
    record_type, klass, _ttl, length = struct.unpack(
        ">HHIH", data[name_end : name_end + 10]
    )
    start = name_end + 10
    end = start + length
    if end > len(data):
        return None
    if record_type != TXT_RECORD_TYPE or klass != DNS_CLASS_IN:
        return ("", end)
    if owner.lower() != expected_name.rstrip(".").lower():
        return ("", end)
    return (read_txt_rdata(data[start:end]), end)


def read_txt_rdata(rdata: bytes) -> str:
    parts: list[str] = []
    offset = 0
    while offset < len(rdata):
        length = rdata[offset]
        offset += 1
        if offset + length > len(rdata):
            return ""
        parts.append(rdata[offset : offset + length].decode(errors="replace"))
        offset += length
    return "".join(parts)


def registrable_domain(domain: str) -> str:
    cleaned = domain.strip().lower().rstrip(".").removeprefix("www.")
    labels = [label for label in cleaned.split(".") if label]
    if len(labels) <= REGISTRABLE_LABELS:
        return ".".join(labels)
    suffix = ".".join(labels[-2:])
    if suffix in MULTI_PART_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


@dataclass(frozen=True)
class FakeDomainIntel:
    age_days: int | None = 400
    website_live: bool | None = True

    def domain_age_days(self, domain: str, now: datetime) -> int | None:
        return self.age_days

    def live_website(self, domain: str) -> bool | None:
        return self.website_live


class HttpDomainIntel:
    def domain_age_days(self, domain: str, now: datetime) -> int | None:
        payload = fetch_json(f"https://rdap.org/domain/{registrable_domain(domain)}")
        if payload is None:
            return None
        registered = registration_date(payload)
        if registered is None:
            return None
        return max(0, (now - registered).days)

    def live_website(self, domain: str) -> bool | None:
        request = http_request(f"https://{domain}/", method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:
                return HTTP_OK <= int(resp.status) < HTTP_SERVER_ERROR
        except urllib.error.HTTPError as error:
            return error.code < HTTP_SERVER_ERROR
        except (urllib.error.URLError, OSError, ValueError):
            return None


def fetch_json(url: str) -> dict[str, object] | None:
    request = http_request(url)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            parsed: object = json.loads(resp.read().decode())
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def registration_date(payload: dict[str, object]) -> datetime | None:
    events = payload.get("events")
    if not isinstance(events, list):
        return None
    for event in events:
        found = registration_from_event(event)
        if found is not None:
            return found
    return None


def registration_from_event(event: object) -> datetime | None:
    if not isinstance(event, dict):
        return None
    if event.get("eventAction") != "registration":
        return None
    raw = event.get("eventDate")
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None
