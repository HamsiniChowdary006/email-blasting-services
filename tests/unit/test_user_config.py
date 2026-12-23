import pytest
from hypothesis import given
from hypothesis import strategies as st
from tests.fakes.sending import scheduler_config
from tests.fakes.user_config import sample_draft, sample_user_config

from mailer.domain.errors import Err, Ok, ProgrammerError
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.user_config import (
    MAX_DAILY_CAP,
    ConfigErrorKind,
    DailyCap,
    SecretValue,
    SesCredentials,
    draft_from_config,
    parse_secret_value,
    parse_user_config,
    scheduler_config_with_cap,
    screening_identity,
    sender_identity,
)

CANARY_SECRET = "canarysecretphrasenotrealcredential"
PARSED_CAP = 250
EFFECTIVE_CAP = 80


def error_fields(result: object) -> dict[str, ConfigErrorKind]:
    assert isinstance(result, Err)
    return {error.field: error.kind for error in result.error}


def test_parse_user_config_normalizes_values() -> None:
    result = parse_user_config(
        sample_draft(
            business_name="  Claims Co  ",
            business_domain="EXAMPLE.com",
            from_address="Sender@Send.Example.COM",
            daily_cap=" 250 ",
            ses_access_key_id="AKIAIOSFODNN7EXAMPLE",
        )
    )

    assert isinstance(result, Ok)
    config = result.value
    assert config.business_name == "Claims Co"
    assert config.business_domain.value == "example.com"
    assert config.from_address.value == "sender@send.example.com"
    assert config.daily_cap.value == PARSED_CAP
    assert config.ses_access_key_id is not None
    assert config.ses_access_key_id.value == "AKIAIOSFODNN7EXAMPLE"


def test_parse_user_config_round_trips_through_draft() -> None:
    config = sample_user_config(
        daily_cap="125", ses_access_key_id="AKIAIOSFODNN7EXAMPLE"
    )

    result = parse_user_config(draft_from_config(config))

    assert result == Ok(config)


@pytest.mark.parametrize(
    ("overrides", "field", "kind"),
    [
        ({"business_name": " "}, "business_name", ConfigErrorKind.REQUIRED),
        ({"business_name": "x" * 121}, "business_name", ConfigErrorKind.TOO_LONG),
        (
            {"from_name": "Team\r\nBcc: a@b.example"},
            "from_name",
            ConfigErrorKind.CONTROL_CHARACTERS,
        ),
        ({"from_name": "Team <x>"}, "from_name", ConfigErrorKind.INVALID_FORMAT),
        ({"postal_address": ""}, "postal_address", ConfigErrorKind.REQUIRED),
        (
            {"business_domain": "https://example.com"},
            "business_domain",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        (
            {"business_domain": "example"},
            "business_domain",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        (
            {"business_domain": "exämple.com"},
            "business_domain",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        (
            {"from_address": "not-an-email"},
            "from_address",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        (
            {"reply_to_address": "a@b"},
            "reply_to_address",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        ({"daily_cap": "0"}, "daily_cap", ConfigErrorKind.OUT_OF_RANGE),
        ({"daily_cap": "501"}, "daily_cap", ConfigErrorKind.OUT_OF_RANGE),
        ({"daily_cap": "-5"}, "daily_cap", ConfigErrorKind.INVALID_FORMAT),
        ({"daily_cap": "many"}, "daily_cap", ConfigErrorKind.INVALID_FORMAT),
        ({"daily_cap": ""}, "daily_cap", ConfigErrorKind.REQUIRED),
        ({"ses_region": "US EAST 1"}, "ses_region", ConfigErrorKind.INVALID_FORMAT),
        ({"ses_region": "us_east_1"}, "ses_region", ConfigErrorKind.INVALID_FORMAT),
        (
            {"ses_access_key_id": "akiaiosfodnn7example"},
            "ses_access_key_id",
            ConfigErrorKind.INVALID_FORMAT,
        ),
        (
            {"ses_access_key_id": "AKIA 123"},
            "ses_access_key_id",
            ConfigErrorKind.INVALID_FORMAT,
        ),
    ],
)
def test_parse_user_config_rejects_invalid_fields(
    overrides: dict[str, str], field: str, kind: ConfigErrorKind
) -> None:
    assert error_fields(parse_user_config(sample_draft(**overrides)))[field] is kind


def test_parse_user_config_collects_every_field_error() -> None:
    result = parse_user_config(
        sample_draft(business_name="", daily_cap="9999", ses_region="nope")
    )

    assert set(error_fields(result)) == {"business_name", "daily_cap", "ses_region"}


def test_sender_address_must_belong_to_business_domain() -> None:
    result = parse_user_config(sample_draft(from_address="sender@other.example.org"))

    assert error_fields(result)["from_address"] is ConfigErrorKind.DOMAIN_MISMATCH


def test_sender_address_on_business_domain_itself_is_allowed() -> None:
    result = parse_user_config(sample_draft(from_address="hello@example.com"))

    assert isinstance(result, Ok)


def test_lookalike_domain_is_not_a_subdomain() -> None:
    result = parse_user_config(sample_draft(from_address="sender@badexample.com"))

    assert error_fields(result)["from_address"] is ConfigErrorKind.DOMAIN_MISMATCH


@given(st.integers(min_value=1, max_value=MAX_DAILY_CAP))
def test_daily_cap_accepts_bounds(cap: int) -> None:
    assert DailyCap(cap).value == cap


@given(st.integers(max_value=0) | st.integers(min_value=MAX_DAILY_CAP + 1))
def test_daily_cap_rejects_out_of_bounds(cap: int) -> None:
    with pytest.raises(ProgrammerError):
        DailyCap(cap)


def test_secret_value_never_appears_in_repr() -> None:
    secret = SecretValue(CANARY_SECRET)
    config = sample_user_config()
    credentials = SesCredentials(config.ses_region, None, secret)

    assert CANARY_SECRET not in repr(secret)
    assert CANARY_SECRET not in repr(credentials)
    assert CANARY_SECRET not in str(credentials)


@pytest.mark.parametrize(
    "raw", ["", "short", "has space in it ok", "line\nbreak-value"]
)
def test_parse_secret_value_rejects_unsafe_secrets(raw: str) -> None:
    assert isinstance(parse_secret_value(raw), Err)


def test_sender_identity_uses_configured_values() -> None:
    identity = sender_identity(sample_user_config(from_name="Acme Team"))

    assert identity.from_name == "Acme Team"
    assert identity.from_address.value == "sender@send.example.com"
    assert identity.reply_to.value == "reply@example.com"
    assert identity.company_name == "Claims Co"
    assert "Springfield" in identity.postal_address


def test_scheduler_config_with_cap_preserves_ramp_and_pacing() -> None:
    base: SchedulerConfig = scheduler_config(
        daily_cap=300, ramp_enabled=True, ramp_caps=(50, 100, 300)
    )

    effective = scheduler_config_with_cap(base, sample_user_config(daily_cap="80"))

    assert effective.daily_cap == EFFECTIVE_CAP
    assert effective.ramp_caps == base.ramp_caps
    assert effective.ramp_enabled is True
    assert effective.timezone == base.timezone
    assert effective.max_per_hour == base.max_per_hour


def test_screening_identity_uses_configured_sender_and_business_domain() -> None:
    identity = screening_identity(sample_user_config(from_name="Acme Team"))

    assert identity.display_name == "Acme Team"
    assert identity.sender_address.value == "sender@send.example.com"
    assert identity.verified_domain == "example.com"
