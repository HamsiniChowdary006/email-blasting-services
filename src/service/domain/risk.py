from service.domain.records import Impersonation, RiskAssessment, RiskOutcome, Signals

APPROVE_MAX_SCORE = 10
REJECT_MIN_SCORE = 80
YOUNG_DOMAIN_DAYS = 30
NEW_DOMAIN_DAYS = 180


def assess(signals: Signals) -> RiskAssessment:
    reasons = hard_reject_reasons(signals)
    if reasons:
        return RiskAssessment(100, RiskOutcome.AUTO_REJECT, reasons)
    scored = scored_reasons(signals)
    score = min(100, sum(points for points, _reason in scored))
    outcome = outcome_for(signals, score)
    return RiskAssessment(score, outcome, tuple(r for _p, r in scored))


def hard_reject_reasons(signals: Signals) -> tuple[str, ...]:
    checks = (
        ("disposable_email", signals.disposable_email),
        ("impersonation_blocked", signals.impersonation is Impersonation.BLOCKED),
    )
    return tuple(name for name, hit in checks if hit)


def scored_reasons(signals: Signals) -> tuple[tuple[int, str], ...]:
    checks = (
        (40, "email_otp_missing", not signals.email_otp_done),
        (20, "domain_proof_missing", not signals.domain_proof_done),
        (15, "email_domain_mismatch", not signals.email_domain_matches),
        (30, "impersonation_suspect", signals.impersonation is Impersonation.SUSPECT),
        age_points(signals.domain_age_days),
        website_points(signals.live_website),
    )
    return tuple((points, name) for points, name, hit in checks if hit)


def age_points(age_days: int | None) -> tuple[int, str, bool]:
    if age_days is None:
        return (10, "domain_age_unknown", True)
    if age_days < YOUNG_DOMAIN_DAYS:
        return (20, "domain_young", True)
    if age_days < NEW_DOMAIN_DAYS:
        return (10, "domain_new", True)
    return (0, "domain_established", False)


def website_points(live: bool | None) -> tuple[int, str, bool]:
    if live is None:
        return (5, "website_unknown", True)
    if not live:
        return (15, "website_not_live", True)
    return (0, "website_live", False)


def outcome_for(signals: Signals, score: int) -> RiskOutcome:
    if score >= REJECT_MIN_SCORE:
        return RiskOutcome.AUTO_REJECT
    if score <= APPROVE_MAX_SCORE and auto_approve_eligible(signals):
        return RiskOutcome.AUTO_APPROVE
    return RiskOutcome.GREY_ZONE


def auto_approve_eligible(signals: Signals) -> bool:
    return (
        signals.email_otp_done
        and signals.domain_proof_done
        and signals.email_domain_matches
        and not signals.disposable_email
        and signals.impersonation is Impersonation.CLEAR
        and signals.domain_age_days is not None
        and signals.domain_age_days >= NEW_DOMAIN_DAYS
        and signals.live_website is True
    )
