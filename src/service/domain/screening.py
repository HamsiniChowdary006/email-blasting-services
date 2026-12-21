import re

from service.domain.records import Impersonation

DISPOSABLE_DOMAINS = frozenset(
    {
        "10minutemail.com",
        "dispostable.com",
        "fakeinbox.com",
        "getnada.com",
        "guerrillamail.com",
        "maildrop.cc",
        "mailinator.com",
        "sharklasers.com",
        "temp-mail.org",
        "tempmail.com",
        "throwawaymail.com",
        "trashmail.com",
        "yopmail.com",
    }
)

OFFICIAL_DOMAINS: dict[str, tuple[str, ...]] = {
    "reserve bank": ("rbi.org.in",),
    "rbi": ("rbi.org.in",),
    "income tax": ("incometax.gov.in", "incometaxindia.gov.in"),
    "uidai": ("uidai.gov.in",),
    "aadhaar": ("uidai.gov.in",),
    "sbi": ("sbi.co.in", "onlinesbi.sbi"),
    "state bank": ("sbi.co.in", "onlinesbi.sbi"),
    "hdfc": ("hdfcbank.com",),
    "icici": ("icicibank.com",),
    "paytm": ("paytm.com",),
    "amazon": ("amazon.com", "amazon.in"),
    "google": ("google.com",),
    "microsoft": ("microsoft.com",),
    "whatsapp": ("whatsapp.com",),
    "government of india": ("gov.in", "nic.in"),
    "govt of india": ("gov.in", "nic.in"),
    "ministry of": ("gov.in", "nic.in"),
}

SUSPECT_TERMS = (
    "bank",
    "govt",
    "government",
    "ministry",
    "official",
    "police",
    "customs",
    "treasury",
    "federal",
    "national insurance",
)


def is_disposable_email(email: str) -> bool:
    _local, _at, domain = email.partition("@")
    return domain.lower() in DISPOSABLE_DOMAINS


def screen_business_name(business_name: str, sending_domain: str) -> Impersonation:
    normalized = normalize(business_name)
    domain = sending_domain.lower()
    for term, official in OFFICIAL_DOMAINS.items():
        if contains_term(normalized, term) and not domain_matches(domain, official):
            return Impersonation.BLOCKED
    if any(contains_term(normalized, term) for term in SUSPECT_TERMS):
        if not domain_matches(domain, ("gov.in", "nic.in", "org.in")):
            return Impersonation.SUSPECT
    return Impersonation.CLEAR


def normalize(text: str) -> str:
    lowered = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return f" {lowered.strip()} "


def contains_term(normalized: str, term: str) -> bool:
    if f" {term} " in normalized:
        return True
    tokens = normalized.split()
    squashed_term = term.replace(" ", "")
    for start in range(len(tokens)):
        joined = ""
        for token in tokens[start:]:
            joined += token
            if joined == squashed_term and token != squashed_term:
                return True
            if len(joined) >= len(squashed_term):
                break
    return False


def domain_matches(domain: str, official: tuple[str, ...]) -> bool:
    return any(domain == item or domain.endswith(f".{item}") for item in official)
