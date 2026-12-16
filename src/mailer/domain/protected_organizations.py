from dataclasses import dataclass


@dataclass(frozen=True)
class ProtectedOrganization:
    name: str
    aliases: tuple[str, ...]
    domains: tuple[str, ...]
    generic_aliases: tuple[str, ...] = ()


PROTECTED_ORGANIZATIONS: tuple[ProtectedOrganization, ...] = (
    ProtectedOrganization(
        "Income Tax Department",
        ("income tax department", "income tax dept", "income tax", "incometax"),
        ("incometax.gov.in", "incometaxindia.gov.in"),
    ),
    ProtectedOrganization(
        "Reserve Bank of India",
        ("reserve bank of india", "reserve bank", "rbi"),
        ("rbi.org.in",),
    ),
    ProtectedOrganization(
        "State Bank of India",
        ("state bank of india", "state bank", "onlinesbi", "sbi"),
        ("sbi.co.in", "onlinesbi.sbi"),
    ),
    ProtectedOrganization(
        "UIDAI",
        ("uidai", "aadhaar", "aadhar"),
        ("uidai.gov.in",),
    ),
    ProtectedOrganization("IRCTC", ("irctc",), ("irctc.co.in",)),
    ProtectedOrganization(
        "Indian Railways",
        ("indian railways", "indian railway"),
        ("indianrailways.gov.in",),
    ),
    ProtectedOrganization(
        "Government of India",
        ("government of india", "govt of india"),
        ("gov.in", "india.gov.in"),
    ),
    ProtectedOrganization(
        "EPFO",
        ("epfo", "employees provident fund"),
        ("epfindia.gov.in",),
    ),
    ProtectedOrganization(
        "GSTN",
        ("gstn", "goods and services tax", "gst"),
        ("gst.gov.in",),
        generic_aliases=("gst",),
    ),
    ProtectedOrganization("SEBI", ("sebi",), ("sebi.gov.in",)),
    ProtectedOrganization("NPCI", ("npci",), ("npci.org.in",)),
    ProtectedOrganization(
        "India Post",
        ("india post", "indian post"),
        ("indiapost.gov.in",),
    ),
    ProtectedOrganization(
        "LIC",
        ("life insurance corporation", "lic"),
        ("licindia.in",),
    ),
    ProtectedOrganization("HDFC Bank", ("hdfc",), ("hdfcbank.com",)),
    ProtectedOrganization("ICICI Bank", ("icici",), ("icicibank.com",)),
    ProtectedOrganization(
        "Axis Bank",
        ("axis bank", "axis"),
        ("axisbank.com",),
        generic_aliases=("axis",),
    ),
    ProtectedOrganization(
        "Punjab National Bank",
        ("punjab national bank", "pnb"),
        ("pnbindia.in",),
    ),
    ProtectedOrganization("Kotak Mahindra Bank", ("kotak",), ("kotak.com",)),
    ProtectedOrganization("Paytm", ("paytm",), ("paytm.com",)),
    ProtectedOrganization("PhonePe", ("phonepe",), ("phonepe.com",)),
    ProtectedOrganization("Flipkart", ("flipkart",), ("flipkart.com",)),
    ProtectedOrganization("Zerodha", ("zerodha",), ("zerodha.com",)),
    ProtectedOrganization(
        "Amazon",
        ("amazon",),
        ("amazon.com", "amazon.in", "amazon.co.uk", "amazon.de", "amazon.ca"),
        generic_aliases=("amazon",),
    ),
    ProtectedOrganization("PayPal", ("paypal",), ("paypal.com",)),
    ProtectedOrganization("Microsoft", ("microsoft",), ("microsoft.com",)),
    ProtectedOrganization("Google", ("google",), ("google.com", "google.co.in")),
    ProtectedOrganization(
        "Apple", ("apple",), ("apple.com",), generic_aliases=("apple",)
    ),
    ProtectedOrganization(
        "Meta",
        ("facebook", "instagram", "whatsapp", "meta"),
        ("meta.com", "facebook.com", "instagram.com", "whatsapp.com"),
        generic_aliases=("meta",),
    ),
    ProtectedOrganization("Netflix", ("netflix",), ("netflix.com",)),
    ProtectedOrganization("LinkedIn", ("linkedin",), ("linkedin.com",)),
    ProtectedOrganization(
        "Internal Revenue Service",
        ("internal revenue service", "irs"),
        ("irs.gov",),
    ),
    ProtectedOrganization(
        "JPMorgan Chase",
        ("jpmorgan chase", "jpmorgan", "chase"),
        ("chase.com", "jpmorganchase.com"),
        generic_aliases=("chase",),
    ),
    ProtectedOrganization(
        "Bank of America",
        ("bank of america",),
        ("bankofamerica.com",),
    ),
    ProtectedOrganization("Wells Fargo", ("wells fargo",), ("wellsfargo.com",)),
    ProtectedOrganization("USPS", ("usps",), ("usps.com",)),
    ProtectedOrganization("DHL", ("dhl",), ("dhl.com",)),
    ProtectedOrganization("FedEx", ("fedex",), ("fedex.com",)),
    ProtectedOrganization("UPS", ("ups",), ("ups.com",), generic_aliases=("ups",)),
)
