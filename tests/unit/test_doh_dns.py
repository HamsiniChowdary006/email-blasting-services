from service.domain.ports import TxtLookup
from service.infra.doh_dns import DohDnsResolver, parse_doh_txt_response

NAME = "_claims-mailer.acme.test"


def payload(data: str, name: str = NAME, record_type: int = 16) -> dict[str, object]:
    return {
        "Status": 0,
        "Answer": [{"name": f"{name}.", "type": record_type, "TTL": 300, "data": data}],
    }


def test_doh_parses_quoted_txt() -> None:
    result = parse_doh_txt_response(payload('"claims-mailer-verify=abc"'), NAME)
    assert result == ("claims-mailer-verify=abc",)


def test_doh_joins_split_txt_strings() -> None:
    result = parse_doh_txt_response(payload('"claims-mailer-verify=ab" "cdef"'), NAME)
    assert result == ("claims-mailer-verify=abcdef",)


def test_doh_rejects_wrong_name_and_type() -> None:
    assert parse_doh_txt_response(payload('"x"', name="other.test"), NAME) == ()
    assert parse_doh_txt_response(payload('"x"', record_type=5), NAME) == ()


def test_doh_falls_back_to_second_provider() -> None:
    calls: list[str] = []

    def transport(url: str) -> dict[str, object] | None:
        calls.append(url)
        if "dns.google" in url:
            return None
        return payload('"claims-mailer-verify=abc"')

    lookup = DohDnsResolver(transport=transport).txt_lookup(NAME)
    assert lookup.records == ("claims-mailer-verify=abc",)
    assert lookup.lookup_failed is False
    assert "cloudflare-dns.com" in calls[1]


def test_doh_udp_fallback_when_providers_fail() -> None:
    class Udp:
        def txt_lookup(self, name: str) -> TxtLookup:
            return TxtLookup(("claims-mailer-verify=udp",), False)

    lookup = DohDnsResolver(transport=lambda url: None, udp=Udp()).txt_lookup(NAME)
    assert lookup.records == ("claims-mailer-verify=udp",)
    assert lookup.lookup_failed is False


def test_doh_all_paths_fail_reports_lookup_failed() -> None:
    class Udp:
        def txt_lookup(self, name: str) -> TxtLookup:
            return TxtLookup((), True)

    lookup = DohDnsResolver(transport=lambda url: None, udp=Udp()).txt_lookup(NAME)
    assert lookup.records == ()
    assert lookup.lookup_failed is True


def test_doh_empty_answer_is_not_lookup_failure() -> None:
    lookup = DohDnsResolver(transport=lambda url: {"Status": 3}).txt_lookup(NAME)
    assert lookup.records == ()
    assert lookup.lookup_failed is False


def test_doh_nxdomain_first_provider_still_tries_second() -> None:
    def transport(url: str) -> dict[str, object] | None:
        if "dns.google" in url:
            return {"Status": 3}
        return payload('"claims-mailer-verify=abc"')

    lookup = DohDnsResolver(transport=transport).txt_lookup(NAME)
    assert lookup.records == ("claims-mailer-verify=abc",)
    assert lookup.lookup_failed is False
    assert lookup.detail == "google=empty cloudflare=found"


def test_doh_empty_first_provider_still_tries_second() -> None:
    def transport(url: str) -> dict[str, object] | None:
        if "dns.google" in url:
            return {"Status": 0}
        return payload('"claims-mailer-verify=abc"')

    lookup = DohDnsResolver(transport=transport).txt_lookup(NAME)
    assert lookup.records == ("claims-mailer-verify=abc",)
    assert lookup.detail == "google=empty cloudflare=found"


def test_doh_all_providers_empty_is_not_found() -> None:
    lookup = DohDnsResolver(transport=lambda url: {"Status": 0}).txt_lookup(NAME)
    assert lookup.records == ()
    assert lookup.lookup_failed is False
    assert lookup.detail == "google=empty cloudflare=empty"


def test_doh_error_then_found_reports_provider_outcomes() -> None:
    def transport(url: str) -> dict[str, object] | None:
        if "dns.google" in url:
            return None
        return payload('"claims-mailer-verify=abc"')

    lookup = DohDnsResolver(transport=transport).txt_lookup(NAME)
    assert lookup.records == ("claims-mailer-verify=abc",)
    assert lookup.detail == "google=error cloudflare=found"


def test_doh_all_providers_error_uses_udp_fallback() -> None:
    class Udp:
        def txt_lookup(self, name: str) -> TxtLookup:
            return TxtLookup((), True)

    lookup = DohDnsResolver(transport=lambda url: None, udp=Udp()).txt_lookup(NAME)
    assert lookup.records == ()
    assert lookup.lookup_failed is True
    assert lookup.detail == "google=error cloudflare=error udp=error"
