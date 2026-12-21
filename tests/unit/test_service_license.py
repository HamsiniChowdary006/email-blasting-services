from datetime import UTC, datetime, timedelta

from mailer.domain.errors import Err, Ok
from service.domain.license_token import (
    issue_license,
    public_key_bytes,
    verify_license,
    verify_with_public_key,
)
from service.domain.records import AccountId, LicenseClaims
from service.infra.adapters import build_txt_query, parse_txt_response

SECRET = b"license-secret-for-tests-1234567890"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def claims(hours: int) -> LicenseClaims:
    return LicenseClaims(
        AccountId(7), "acme.example.com", NOW, NOW + timedelta(hours=hours), "jti-1"
    )


def test_license_round_trip_within_48_hours() -> None:
    issued = issue_license(SECRET, claims(48))
    assert isinstance(issued, Ok)
    verified = verify_license(SECRET, issued.value, NOW + timedelta(hours=47))
    assert isinstance(verified, Ok)
    assert verified.value.account_id == AccountId(7)


def test_license_longer_than_48_hours_is_refused() -> None:
    assert isinstance(issue_license(SECRET, claims(49)), Err)


def test_expired_and_tampered_licenses_fail() -> None:
    issued = issue_license(SECRET, claims(48))
    assert isinstance(issued, Ok)
    assert isinstance(
        verify_license(SECRET, issued.value, NOW + timedelta(hours=48)), Err
    )
    tampered = issued.value[:-2] + "aa"
    assert isinstance(verify_license(SECRET, tampered, NOW), Err)
    assert isinstance(verify_license(b"other-secret", issued.value, NOW), Err)


def test_desktop_can_verify_with_public_key_only() -> None:
    issued = issue_license(SECRET, claims(48))
    assert isinstance(issued, Ok)
    verified = verify_with_public_key(public_key_bytes(SECRET), issued.value, NOW)
    assert isinstance(verified, Ok)


def test_dns_txt_query_and_response_parsing() -> None:
    query = build_txt_query("_claims-mailer.acme.example.com", 0x4242)
    assert b"_claims-mailer" in query
    value = b"claims-mailer-verify=abc"
    header = bytes.fromhex("424281800001000100000000")
    question = query[12:]
    answer = b"\xc0\x0c" + (16).to_bytes(2, "big") + (1).to_bytes(2, "big")
    answer += (300).to_bytes(4, "big")
    rdata = bytes([len(value)]) + value
    answer += len(rdata).to_bytes(2, "big") + rdata
    assert parse_txt_response(
        header + question + answer, 0x4242, "_claims-mailer.acme.example.com"
    ) == (value.decode(),)
    assert parse_txt_response(b"short", 0x4242, "_claims-mailer.acme.example.com") == ()
