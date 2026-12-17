import json
import socket
import struct
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError

DNS_SERVER = "8.8.8.8"
DNS_PORT = 53
DNS_TIMEOUT_SECONDS = 5
TXT_RECORD_TYPE = 16
HTTP_TIMEOUT_SECONDS = 5
DNS_HEADER_BYTES = 12
DNS_POINTER_MASK = 0xC0
HTTP_OK = 200
HTTP_SERVER_ERROR = 500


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


class StubOtpMailer:
    def __init__(self, provider: str, api_key_present: bool) -> None:
        self.provider = provider
        self.api_key_present = api_key_present

    def deliver_otp(self, email: str, code: str) -> Result[None, SendError]:
        if not self.api_key_present:
            return Err(
                SendError(
                    ErrorClass.CONFIGURATION,
                    "otp_provider_not_configured",
                    f"{self.provider} OTP delivery is not configured.",
                )
            )
        return Err(
            SendError(
                ErrorClass.CONFIGURATION,
                "otp_provider_not_wired",
                f"{self.provider} OTP delivery adapter is not wired yet.",
            )
        )


class FakeDnsResolver:
    def __init__(self) -> None:
        self.records: dict[str, tuple[str, ...]] = {}

    def add(self, name: str, value: str) -> None:
        self.records[name] = (*self.records.get(name, ()), value)

    def txt_records(self, name: str) -> tuple[str, ...]:
        return self.records.get(name, ())


class UdpDnsResolver:
    def txt_records(self, name: str) -> tuple[str, ...]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(DNS_TIMEOUT_SECONDS)
                sock.sendto(build_txt_query(name), (DNS_SERVER, DNS_PORT))
                data, _address = sock.recvfrom(4096)
        except OSError:
            return ()
        return parse_txt_response(data)


def build_txt_query(name: str) -> bytes:
    header = struct.pack(">HHHHHH", 0x4242, 0x0100, 1, 0, 0, 0)
    labels = b"".join(
        bytes([len(part)]) + part.encode() for part in name.rstrip(".").split(".")
    )
    return header + labels + b"\x00" + struct.pack(">HH", TXT_RECORD_TYPE, 1)


def parse_txt_response(data: bytes) -> tuple[str, ...]:
    if len(data) < DNS_HEADER_BYTES:
        return ()
    header = struct.unpack(">HHHHHH", data[:DNS_HEADER_BYTES])
    questions, answers = header[2], header[3]
    offset = skip_questions(data, DNS_HEADER_BYTES, questions)
    if offset is None:
        return ()
    return read_answers(data, offset, answers)


def skip_questions(data: bytes, offset: int, count: int) -> int | None:
    current = offset
    for _ in range(count):
        skipped = skip_name(data, current)
        if skipped is None or skipped + 4 > len(data):
            return None
        current = skipped + 4
    return current


def skip_name(data: bytes, offset: int) -> int | None:
    while offset < len(data):
        length = data[offset]
        if length == 0:
            return offset + 1
        if length & DNS_POINTER_MASK == DNS_POINTER_MASK:
            return offset + 2
        offset += 1 + length
    return None


def read_answers(data: bytes, offset: int, count: int) -> tuple[str, ...]:
    records: list[str] = []
    for _ in range(count):
        parsed = read_answer(data, offset)
        if parsed is None:
            break
        value, offset = parsed
        if value:
            records.append(value)
    return tuple(records)


def read_answer(data: bytes, offset: int) -> tuple[str, int] | None:
    name_end = skip_name(data, offset)
    if name_end is None or name_end + 10 > len(data):
        return None
    record_type, _klass, _ttl, length = struct.unpack(
        ">HHIH", data[name_end : name_end + 10]
    )
    start = name_end + 10
    end = start + length
    if end > len(data):
        return None
    if record_type != TXT_RECORD_TYPE:
        return ("", end)
    return (read_txt_rdata(data[start:end]), end)


def read_txt_rdata(rdata: bytes) -> str:
    parts: list[str] = []
    offset = 0
    while offset < len(rdata):
        length = rdata[offset]
        offset += 1
        parts.append(rdata[offset : offset + length].decode(errors="replace"))
        offset += length
    return "".join(parts)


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
        payload = fetch_json(f"https://rdap.org/domain/{domain}")
        if payload is None:
            return None
        registered = registration_date(payload)
        if registered is None:
            return None
        return max(0, (now - registered).days)

    def live_website(self, domain: str) -> bool | None:
        request = urllib.request.Request(
            f"https://{domain}/", method="HEAD", headers={"User-Agent": "verify/1"}
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as resp:
                return HTTP_OK <= int(resp.status) < HTTP_SERVER_ERROR
        except urllib.error.HTTPError as error:
            return error.code < HTTP_SERVER_ERROR
        except (urllib.error.URLError, OSError, ValueError):
            return None


def fetch_json(url: str) -> dict[str, object] | None:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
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
