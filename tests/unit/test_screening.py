import pytest

from mailer.domain.protected_organizations import PROTECTED_ORGANIZATIONS
from mailer.domain.screening import (
    ScreeningField,
    ScreeningIdentity,
    ScreeningRequest,
    ViolationKind,
    normalize_for_screening,
    screen_message,
)
from mailer.domain.values import EmailAddress


def identity(
    display_name: str = "Claims Co",
    sender: str = "sender@send.example.com",
    verified_domain: str = "example.com",
) -> ScreeningIdentity:
    return ScreeningIdentity(display_name, EmailAddress(sender), verified_domain)


def screen(
    subject: str = "Following up",
    body: str = "Hello, a short note about your claim.",
    who: ScreeningIdentity | None = None,
) -> tuple[str, ...]:
    request = ScreeningRequest(who if who is not None else identity(), subject, body)
    return tuple(
        f"{violation.field.value}:{violation.organization}"
        for violation in screen_message(request)
    )


def test_seed_blocklist_covers_required_organizations() -> None:
    names = {organization.name for organization in PROTECTED_ORGANIZATIONS}
    required = {
        "Income Tax Department",
        "Reserve Bank of India",
        "State Bank of India",
        "UIDAI",
        "IRCTC",
        "Amazon",
        "PayPal",
        "Microsoft",
        "Google",
    }
    assert required <= names
    for organization in PROTECTED_ORGANIZATIONS:
        assert organization.aliases
        assert organization.domains


def test_sender_outside_verified_domain_is_blocked() -> None:
    who = identity(sender="sender@other.example.net", verified_domain="example.com")
    violations = screen_message(ScreeningRequest(who, "Hello", "Body"))
    assert [violation.kind for violation in violations] == [
        ViolationKind.SENDER_DOMAIN_MISMATCH
    ]
    assert violations[0].field is ScreeningField.SENDER_ADDRESS


def test_sender_on_subdomain_of_verified_domain_passes() -> None:
    assert screen(who=identity(sender="a@mail.example.com")) == ()
    assert screen(who=identity(sender="a@example.com")) == ()


def test_lookalike_sender_domain_is_blocked() -> None:
    who = identity(sender="a@notexample.com", verified_domain="example.com")
    assert screen(who=who) != ()
    who = identity(sender="a@example.com.evil.example.net")
    assert screen(who=who) != ()


@pytest.mark.parametrize(
    "display_name",
    [
        "SBI",
        "SBI Official",
        "Official SBI Alerts",
        "s.b.i support",
        "Income Tax Department",
        "INCOME-TAX  DEPARTMENT",
        "Amazon Support",
        "PayPal Security Team",
        "Aadhaar",
        "IRCTC Alerts",
        "Microsoft Account Team",
        "Google",
    ],
)
def test_display_name_impersonation_is_blocked(display_name: str) -> None:
    assert screen(who=identity(display_name=display_name)) != ()


@pytest.mark.parametrize(
    "subject",
    [
        "Your SBI account will be blocked",
        "Income Tax refund notice",
        "RBI circular for all banks",
        "Update your Aadhaar now",
        "IRCTC booking confirmation",
        "PayPal: action required",
        "Microsoft account security alert",
        "Google verification code",
        "Amazon account alert",
        "Apple support: verify your account",
    ],
)
def test_subject_impersonation_is_blocked(subject: str) -> None:
    assert screen(subject=subject) != ()


@pytest.mark.parametrize(
    "subject,body",
    [
        ("Amazon rainforest tour photos", "We trekked the Amazon basin."),
        ("Apple pie recipe inside", "Bake the apple slices for an hour."),
        ("Our axis of growth", "The chart axis shows steady growth."),
        ("Following up", "We host on Amazon Web Services and Google Cloud."),
        ("Following up", "The river near the Amazon rainforest is wide."),
        ("Claims update", "Your claim with us is progressing well."),
        ("Meta analysis of claims", "A meta study of claim outcomes."),
    ],
)
def test_generic_words_without_impersonation_context_pass(
    subject: str, body: str
) -> None:
    assert screen(subject=subject, body=body) == ()


def test_body_impersonation_with_credential_context_is_blocked() -> None:
    body = "Dear customer, your SBI account is blocked. Verify your OTP now."
    assert "body:State Bank of India" in screen(body=body)


def test_body_mention_without_context_passes() -> None:
    body = "Our office is opposite the SBI branch on MG Road."
    assert screen(body=body) == ()


def test_own_brand_passes_when_verified_domain_matches() -> None:
    who = identity(
        display_name="Amazon",
        sender="news@amazon.in",
        verified_domain="amazon.in",
    )
    assert screen(subject="Amazon order update", who=who) == ()


def test_own_brand_subdomain_of_organization_domain_passes() -> None:
    who = identity(
        display_name="SBI",
        sender="alerts@mail.sbi.co.in",
        verified_domain="mail.sbi.co.in",
    )
    assert screen(subject="SBI statement ready", who=who) == ()


def test_brand_name_with_unrelated_domain_is_blocked() -> None:
    who = identity(
        display_name="Amazon",
        sender="news@amazon-deals.example.com",
        verified_domain="amazon-deals.example.com",
    )
    assert screen(who=who) != ()


@pytest.mark.parametrize(
    "subject",
    [
        "S B I account alert",
        "s.b.i. account alert",
        "SB1 account alert",
        "5BI account alert",
        "PayPa1 security alert",
        "P@ypal security alert",
        "G00gle verification",
        "gooogle verification",
        "Micr0soft account alert",
        "IncomeTax refund",
        "income tax dept refund",
        "Aadhar update",
        "Amaz0n account alert",
        "A m a z o n account alert",
        "paypal-support alert",
        "support-paypal alert",
        "sbialerts for you",
        "officialsbi notice",
        "sbi123 notice",
    ],
)
def test_trivial_evasions_are_blocked(subject: str) -> None:
    assert screen(subject=subject) != ()


def test_homoglyph_evasion_is_blocked() -> None:
    cyrillic_a = "а"
    assert screen(subject=f"Am{cyrillic_a}zon account alert") != ()
    assert screen(subject="Pаypal alert") != ()


def test_zero_width_and_accent_evasion_is_blocked() -> None:
    assert screen(subject="Pay\u200bPal alert") != ()
    assert screen(subject="Góogle verification") != ()


def test_normalization_is_stable_and_plain() -> None:
    assert normalize_for_screening("  S.B.I.  Official!! ") == "s b i official"
    assert normalize_for_screening("G00GLE") == "google"
    assert normalize_for_screening("Café") == "cafe"


def test_violation_names_field_and_organization() -> None:
    violations = screen_message(ScreeningRequest(identity(), "SBI alert", "Plain body"))
    assert violations[0].field is ScreeningField.SUBJECT
    assert violations[0].organization == "State Bank of India"
    assert violations[0].kind is ViolationKind.PROTECTED_ORGANIZATION


def test_brand_in_sender_local_part_is_blocked() -> None:
    who = identity(sender="sbi.official@example.com")
    assert "sender_address:State Bank of India" in screen(who=who)
    who = identity(sender="amazon-support@example.com")
    assert screen(who=who) != ()
