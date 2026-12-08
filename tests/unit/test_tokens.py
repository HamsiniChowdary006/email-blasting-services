from mailer.domain.errors import Err, Ok
from mailer.domain.tokens import (
    TokenRejection,
    TokenSubject,
    make_unsubscribe_token,
    unsubscribe_url,
    verify_unsubscribe_token,
)
from mailer.domain.values import CampaignId, EmailAddress

SECRET = b"test-secret-key-with-at-least-32-characters"
EMAIL = EmailAddress("jane@example.com")
CAMPAIGN = CampaignId(7)


def test_token_round_trips_email_and_campaign() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)

    result = verify_unsubscribe_token(token, SECRET)

    assert result == Ok(TokenSubject(EMAIL, CAMPAIGN))


def test_token_is_url_safe() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)

    assert all(character.isalnum() or character in "-_." for character in token)


def test_token_rejects_tampered_signature() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)
    payload, tag = token.split(".")
    replacement = "A" if tag[0] != "A" else "B"
    tampered = f"{payload}.{replacement}{tag[1:]}"

    result = verify_unsubscribe_token(tampered, SECRET)

    assert result == Err(TokenRejection.BAD_SIGNATURE)


def test_token_rejects_tampered_payload() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)
    other = make_unsubscribe_token(EmailAddress("john@example.com"), CAMPAIGN, SECRET)
    payload = other.split(".")[0]
    tampered = f"{payload}.{token.split('.')[1]}"

    result = verify_unsubscribe_token(tampered, SECRET)

    assert result == Err(TokenRejection.BAD_SIGNATURE)


def test_token_rejects_wrong_secret() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)

    result = verify_unsubscribe_token(token, b"another-secret-key-32-characters-long")

    assert result == Err(TokenRejection.BAD_SIGNATURE)


def test_token_rejects_malformed_values() -> None:
    for malformed in ("", "no-dot", "a.b.c", ".", "x" * 600):
        assert verify_unsubscribe_token(malformed, SECRET) == Err(
            TokenRejection.MALFORMED
        )


def test_token_never_expires() -> None:
    token = make_unsubscribe_token(EMAIL, CAMPAIGN, SECRET)

    assert isinstance(verify_unsubscribe_token(token, SECRET), Ok)


def test_unsubscribe_url_joins_base_and_token() -> None:
    url = unsubscribe_url("https://mailer.example.com/", "abc.def")

    assert url == "https://mailer.example.com/unsubscribe/abc.def"
