import json

import pytest
from tests.fakes.ses_setup import identity_snapshot
from tests.fakes.user_config import sample_user_config

from mailer.domain.ses_setup import (
    dmarc_domain,
    dns_records,
    iam_policy_text,
    monthly_volume,
    production_use_case_text,
    valid_sending_subdomain,
)

CONFIG = sample_user_config(daily_cap="250", ses_access_key_id="AKIAEXAMPLE1234567")
EXPECTED_MONTHLY = 5500


def test_dns_records_use_live_dkim_tokens_and_zone() -> None:
    records = dns_records(
        "send.example.com", "example.com", identity_snapshot("send.example.com")
    )

    assert [(record.kind, record.host, record.value) for record in records] == [
        (
            "CNAME",
            "token-one._domainkey.send.example.com",
            "token-one.dkim.amazonses.com",
        ),
        (
            "CNAME",
            "token-two._domainkey.send.example.com",
            "token-two.dkim.amazonses.com",
        ),
        (
            "CNAME",
            "token-three._domainkey.send.example.com",
            "token-three.dkim.amazonses.com",
        ),
        ("TXT", "send.example.com", "v=spf1 include:amazonses.com ~all"),
        (
            "TXT",
            "_dmarc.example.com",
            "v=DMARC1; p=none; rua=mailto:dmarc@example.com; fo=1",
        ),
    ]


def test_dns_records_show_placeholders_before_credentials() -> None:
    records = dns_records("send.example.com", "example.com", None)

    assert records[0].host == "<token>._domainkey.send.example.com"
    assert records[0].value == "<token>.dkim.amazonses.com"
    assert records[0].is_placeholder is True
    assert records[-1].is_placeholder is False


def test_production_text_derives_volume_from_daily_cap() -> None:
    text = production_use_case_text(CONFIG)

    assert monthly_volume(250) == EXPECTED_MONTHLY
    assert "250 messages per day" in text
    assert "5,500 messages per month" in text
    assert "Claims Co" in text
    assert "example.com" in text
    assert "one-click unsubscribe" in text


def test_iam_policy_is_least_privilege_and_valid_json() -> None:
    policy = json.loads(
        iam_policy_text(
            "ap-south-1",
            "send.example.com",
            ("client@example.com", "tester@example.org"),
        )
    )

    statements = policy["Statement"]
    actions = [action for statement in statements for action in statement["Action"]]
    assert sorted(actions) == [
        "ses:GetAccount",
        "ses:GetEmailIdentity",
        "ses:SendEmail",
        "ses:SendRawEmail",
    ]
    send = next(s for s in statements if "ses:SendEmail" in s["Action"])
    assert send["Resource"] == [
        "arn:aws:ses:ap-south-1:YOUR_AWS_ACCOUNT_ID:identity/*",
        "arn:aws:ses:ap-south-1:YOUR_AWS_ACCOUNT_ID:configuration-set/*",
    ]
    assert all("Condition" not in statement for statement in statements)
    read = next(s for s in statements if s["Action"] == ["ses:GetEmailIdentity"])
    assert (
        "arn:aws:ses:ap-south-1:YOUR_AWS_ACCOUNT_ID:identity/client@example.com"
        in (read["Resource"])
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("send.example.com", True),
        ("example.com", True),
        ("mail.send.example.com", False),
        ("other.example.org", False),
        ("send.example.com.evil.example.org", False),
        ("not a domain", False),
        ("", False),
    ],
)
def test_sending_subdomain_must_cover_the_from_address(
    value: str, expected: bool
) -> None:
    assert valid_sending_subdomain(value, CONFIG) is expected


def test_dmarc_domain_uses_parent_when_business_domain_is_the_subdomain() -> None:
    assert dmarc_domain("send.example.com", "example.com") == "example.com"
    assert dmarc_domain("send.example.com", "send.example.com") == "example.com"
    assert dmarc_domain("example.com", "example.com") == "example.com"
