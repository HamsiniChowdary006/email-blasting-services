import pytest
from hypothesis import given
from hypothesis import strategies as st

from mailer.domain.errors import Err, Ok
from mailer.domain.values import EmailAddress, EmailRejection, email_address


@pytest.mark.parametrize(
    ("raw_value", "rejection"),
    [
        ("", EmailRejection.EMPTY),
        ("plainaddress", EmailRejection.MISSING_AT),
        ("a@b@example.com", EmailRejection.MULTIPLE_AT),
        (".name@example.com", EmailRejection.BAD_LOCAL),
        ("name@example", EmailRejection.BAD_DOMAIN),
        ("name@127.0.0.1", EmailRejection.BAD_DOMAIN),
        ("name@exa mple.com", EmailRejection.NON_ASCII),
        ("name\r@example.com", EmailRejection.CONTROL_CHARACTERS),
    ],
)
def test_email_address_rejects_invalid_input(
    raw_value: str, rejection: EmailRejection
) -> None:
    result = email_address(raw_value)

    assert result == Err(rejection)


def test_email_address_normalizes_case_and_outer_whitespace() -> None:
    result = email_address("  Example+Tag@EXAMPLE.COM  ")

    assert result == Ok(EmailAddress("example+tag@example.com"))


def test_email_address_string_value_is_normalized_value() -> None:
    assert str(EmailAddress("person@example.com")) == "person@example.com"


def test_email_address_rejects_non_header_control_characters() -> None:
    assert email_address("person\x01@example.com") == Err(
        EmailRejection.CONTROL_CHARACTERS
    )


@given(st.text())
def test_email_address_never_accepts_control_characters(raw_value: str) -> None:
    result = email_address(raw_value + "\n")

    assert result == Err(EmailRejection.CONTROL_CHARACTERS)


@given(st.text(alphabet=st.characters(min_codepoint=0x21, max_codepoint=0x7E)))
def test_email_address_rejects_unicode_characters(raw_value: str) -> None:
    result = email_address(raw_value + "é")

    assert result == Err(EmailRejection.NON_ASCII)


@given(st.text())
def test_email_address_normalization_is_idempotent(raw_value: str) -> None:
    result = email_address(raw_value)
    if isinstance(result, Err):
        return

    assert email_address(result.value.value) == result
