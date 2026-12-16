from hypothesis import given, settings
from hypothesis import strategies as st

from mailer.domain.screening import (
    ScreeningIdentity,
    ScreeningRequest,
    normalize_for_screening,
    screen_message,
)
from mailer.domain.values import EmailAddress

IDENTITY = ScreeningIdentity(
    "Claims Co", EmailAddress("sender@send.example.com"), "example.com"
)
BRAND_SUBJECTS = (
    "SBI account alert",
    "PayPal security alert",
    "Income Tax refund notice",
    "Google verification",
    "Amazon account alert",
    "Microsoft account team",
)
SEPARATORS = (" ", "  ", "-", ".", "_", "/", " * ", "\t")


def mangle(subject: str, separator: str, shout: bool) -> str:
    words = subject.split(" ")
    joined = separator.join(words)
    return joined.upper() if shout else joined


@given(
    subject=st.sampled_from(BRAND_SUBJECTS),
    separator=st.sampled_from(SEPARATORS),
    shout=st.booleans(),
)
@settings(max_examples=60)
def test_separator_and_case_mangling_never_unblocks(
    subject: str, separator: str, shout: bool
) -> None:
    mangled = mangle(subject, separator, shout)
    violations = screen_message(ScreeningRequest(IDENTITY, mangled, "Plain body"))
    assert violations


@given(
    prefix=st.text(alphabet="abcdefghjklmnopqrtuvwxyz ", max_size=20),
    suffix=st.text(alphabet="abcdefghjklmnopqrtuvwxyz ", max_size=20),
)
@settings(max_examples=60)
def test_adding_words_around_a_brand_never_unblocks(prefix: str, suffix: str) -> None:
    subject = f"{prefix} SBI official {suffix}"
    violations = screen_message(ScreeningRequest(IDENTITY, subject, "Plain body"))
    assert violations


@given(text=st.text(max_size=80))
@settings(max_examples=80)
def test_normalization_is_idempotent(text: str) -> None:
    once = normalize_for_screening(text)
    assert normalize_for_screening(once) == once


@given(
    subject=st.text(alphabet="bcdfhjklqrtvwxz ", max_size=40),
    body=st.text(alphabet="bcdfhjklqrtvwxz ", max_size=80),
)
@settings(max_examples=60)
def test_plain_text_without_brands_always_passes(subject: str, body: str) -> None:
    violations = screen_message(
        ScreeningRequest(IDENTITY, subject or "Hello", body or "Body")
    )
    assert violations == ()
