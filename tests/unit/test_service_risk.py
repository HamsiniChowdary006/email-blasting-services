from hypothesis import given, settings
from hypothesis import strategies as st

from service.domain.records import Impersonation, RiskOutcome, Signals
from service.domain.risk import assess
from service.domain.screening import is_disposable_email, screen_business_name

MAX_SCORE = 100

signal_strategy = st.builds(
    Signals,
    email_otp_done=st.booleans(),
    domain_proof_done=st.booleans(),
    email_domain_matches=st.booleans(),
    disposable_email=st.booleans(),
    domain_age_days=st.one_of(st.none(), st.integers(min_value=0, max_value=5000)),
    live_website=st.one_of(st.none(), st.booleans()),
    impersonation=st.sampled_from(list(Impersonation)),
)


def good_signals() -> Signals:
    return Signals(True, True, True, False, 400, True, Impersonation.CLEAR)


def test_clean_signals_auto_approve() -> None:
    result = assess(good_signals())
    assert result.outcome is RiskOutcome.AUTO_APPROVE
    assert result.score == 0


def test_missing_domain_proof_is_grey_zone() -> None:
    signals = Signals(True, False, True, False, 400, True, Impersonation.CLEAR)
    assert assess(signals).outcome is RiskOutcome.GREY_ZONE


def test_disposable_email_auto_rejects() -> None:
    signals = Signals(True, True, True, True, 400, True, Impersonation.CLEAR)
    result = assess(signals)
    assert result.outcome is RiskOutcome.AUTO_REJECT
    assert "disposable_email" in result.reasons


def test_blocked_impersonation_auto_rejects() -> None:
    signals = Signals(True, True, True, False, 400, True, Impersonation.BLOCKED)
    assert assess(signals).outcome is RiskOutcome.AUTO_REJECT


@given(signal_strategy)
@settings(max_examples=300)
def test_auto_approve_requires_otp_and_domain_proof(signals: Signals) -> None:
    if assess(signals).outcome is RiskOutcome.AUTO_APPROVE:
        assert signals.email_otp_done
        assert signals.domain_proof_done
        assert not signals.disposable_email
        assert signals.impersonation is Impersonation.CLEAR


@given(signal_strategy)
@settings(max_examples=300)
def test_disposable_or_blocked_never_approves(signals: Signals) -> None:
    if signals.disposable_email or signals.impersonation is Impersonation.BLOCKED:
        assert assess(signals).outcome is RiskOutcome.AUTO_REJECT


@given(signal_strategy)
@settings(max_examples=300)
def test_score_is_bounded_and_deterministic(signals: Signals) -> None:
    first = assess(signals)
    assert first == assess(signals)
    assert 0 <= first.score <= MAX_SCORE


@given(signal_strategy)
@settings(max_examples=300)
def test_removing_domain_proof_never_lowers_risk(signals: Signals) -> None:
    without = Signals(
        signals.email_otp_done,
        False,
        signals.email_domain_matches,
        signals.disposable_email,
        signals.domain_age_days,
        signals.live_website,
        signals.impersonation,
    )
    assert assess(without).score >= assess(signals).score


def test_screening_blocks_brand_impersonation() -> None:
    assert screen_business_name("SBI Cards", "evil.example.com") is (
        Impersonation.BLOCKED
    )
    assert screen_business_name("SBI Cards", "sbi.co.in") is Impersonation.CLEAR
    assert screen_business_name("Acme Traders", "acme.example.com") is (
        Impersonation.CLEAR
    )
    assert screen_business_name("National Bank Services", "nb.example.com") is (
        Impersonation.SUSPECT
    )


def test_disposable_detection() -> None:
    assert is_disposable_email("a@mailinator.com")
    assert not is_disposable_email("a@acme.example.com")
