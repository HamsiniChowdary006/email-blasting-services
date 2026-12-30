import re
from pathlib import Path

from tools.checks.common import read_text
from tools.checks.download_manifest import (
    MANIFEST_RELATIVE,
    check_manifest,
    load_manifest,
)

PLACEHOLDER_DOMAIN = "PLACEHOLDER-DOMAIN.example"
CONFIG_RELATIVE = "site/assets/config.js"
REQUIRED_FILES = (
    "site/index.html",
    "site/verification.html",
    "site/ses-setup.html",
    "site/rules.html",
    "site/support.html",
    "site/terms.html",
    "site/privacy.html",
    "site/assets/site.css",
    "site/assets/site.js",
    "site/assets/favicon.svg",
    CONFIG_RELATIVE,
    MANIFEST_RELATIVE,
    "site/_headers",
    "site/README.md",
    "docs/RELEASE_CHECKLIST.md",
)
PAGE_MARKERS: dict[str, tuple[str, ...]] = {
    "site/index.html": (
        "your own Amazon SES account",
        "Every account is verified first",
        "Windows SmartScreen",
        "More info",
        "Run anyway",
        "Get-FileHash",
        "System requirements",
        "Windows 10 or Windows 11, 64-bit",
        "No pricing has been announced yet",
        "Download not yet available",
    ),
    "site/verification.html": (
        "DNS TXT record",
        "government ID plus a live selfie check",
        "Didit",
        "up to three\nattempts",
        "One account per person",
        "Additional verification or review may be\nrequired",
        "no pre-approved accounts",
        "we do not store\nID images or biometrics",
        "deleted 30 days after the verification decision",
        "sign-in is by one-time code",
    ),
    "site/ses-setup.html": (
        "first-run wizard",
        "DKIM, SPF and",
        "production access",
        "96 hours",
        "least-privilege IAM credentials",
        "simulator",
    ),
    "site/rules.html": (
        "must not impersonate any government body or private organisation",
        "unsubscribe link",
        "postal address",
        "daily cap",
        "suspended",
        "closed\npermanently",
    ),
    "site/support.html": (
        "Never send us secrets",
        "SHA-256 checksum",
    ),
    "site/terms.html": (
        "One account per person",
        "no\npre-approved accounts",
        "Additional\nverification or review may be required",
        "your own Amazon SES account",
        "You pay Amazon directly",
        "must not impersonate any government body or private organisation",
        "No\nspam, and no bought or scraped lists",
        "unsubscribe link",
        "Suppressed\naddresses",
        "closed\npermanently",
        "Activation Notice",
        "5 business days",
        "7 business days",
        "14 calendar days",
        "reason category",
        "e-sign audit certificate",
        "real legal name",
        "landing pages, forms and consent",
        "CAN-SPAM",
        "misleading delivery",
        "written authorisation",
        "material breach",
        "root credentials",
        "do not guarantee SES production access",
        "non-exclusive, non-transferable",
        "reverse-engineer",
        "30 days",
        "export your\ncontacts, campaigns and suppression list",
        "24 months",
        "payment card details, health data, biometric data",
        "data-support-email",
    ),
    "site/privacy.html": (
        "Account details",
        "verification status and outcome",
        "Didit",
        "we do not store ID images or biometrics",
        "deleted 30 days after the\nverification decision",
        "never sees your recipients, your templates",
        "Upload logs",
        "24 months from the event, then deleted",
        "30 days to export your contacts",
        "payment card details, health data, biometric data",
        "e-sign audit certificates",
        "one-time code",
        "data-support-email",
    ),
}
FORBIDDEN_DISCLOSURES = (
    "hidden human review",
    "human review queue",
    "manual review",
    "grey zone",
    "gray zone",
    "review queue",
    "checked by a person",
    "a person reviews",
    "pending-review",
)
CHECKLIST_MARKERS = (
    "Flip the GitHub repository to private",
    "before any",
    "repoPrivateConfirmed",
    "tools.site.release_manifest",
    "SHA256SUMS.txt",
    "R2 bucket",
    "Get-FileHash",
    "SmartScreen",
    "Code signing is the first post-launch upgrade",
    "legal review of the terms and privacy pages",
    "30-day identity document retention",
)
LINK_ATTRIBUTE = re.compile(r'(?:href|src)="(?P<target>[^"]+)"')


def config_value(source: str, name: str) -> str:
    match = re.search(rf'{name}:\s*"(?P<value>[^"]*)"', source)
    return match.group("value") if match else ""


def config_flag(source: str, name: str) -> bool:
    return re.search(rf"{name}:\s*true\b", source) is not None


def gate_open(config_source: str) -> bool:
    return (
        config_flag(config_source, "downloadEnabled")
        and config_flag(config_source, "repoPrivateConfirmed")
        and PLACEHOLDER_DOMAIN not in config_value(config_source, "domain")
    )


def marker_failures(
    relative: str, source: str, markers: tuple[str, ...], noun: str
) -> list[str]:
    return [
        f"{relative}:1: Keep the {noun} {marker!r} instead."
        for marker in markers
        if marker not in source
    ]


def check(root: Path) -> list[str]:
    failures: list[str] = []
    config_source = read_text(root, CONFIG_RELATIVE, failures)
    manifest = load_manifest(root, failures)
    for relative in REQUIRED_FILES:
        read_text(root, relative, failures)
    failures.extend(check_placeholder(root))
    failures.extend(check_config(config_source, manifest))
    failures.extend(check_manifest(root, manifest, gate_open(config_source)))
    failures.extend(check_pages(root, manifest, config_source))
    failures.extend(check_assets(root))
    return failures


def check_placeholder(root: Path) -> list[str]:
    failures: list[str] = []
    site = root / "site"
    if not site.is_dir():
        return failures
    for path in sorted(site.rglob("*")):
        if not path.is_file() or path == root / CONFIG_RELATIVE:
            continue
        if PLACEHOLDER_DOMAIN in path.read_text(encoding="utf-8", errors="ignore"):
            relative = path.relative_to(root).as_posix()
            failures.append(
                f"{relative}:1: Keep the placeholder domain only in the one "
                f"config constant in {CONFIG_RELATIVE} instead."
            )
    return failures


def check_config(config_source: str, manifest: dict[str, object]) -> list[str]:
    failures: list[str] = []
    domain = config_value(config_source, "domain")
    if not domain:
        failures.append(f"{CONFIG_RELATIVE}:1: Define the site domain here instead.")
        return failures
    if config_value(config_source, "supportEmail") != f"help@{domain}":
        failures.append(
            f"{CONFIG_RELATIVE}:1: Set the support email to help@{domain} "
            "instead; that is the monitored support mailbox."
        )
    if config_value(config_source, "downloadBaseUrl") != f"https://downloads.{domain}":
        failures.append(
            f"{CONFIG_RELATIVE}:1: Set the download base URL to exactly "
            f"https://downloads.{domain} instead."
        )
    failures.extend(check_launch_gate(config_source, domain, manifest))
    return failures


def check_launch_gate(
    config_source: str, domain: str, manifest: dict[str, object]
) -> list[str]:
    failures: list[str] = []
    if config_flag(config_source, "downloadEnabled") and not config_flag(
        config_source, "repoPrivateConfirmed"
    ):
        failures.append(
            f"{CONFIG_RELATIVE}:1: Flip the repository private and confirm it "
            "before enabling the download instead."
        )
    if config_flag(config_source, "downloadEnabled") and domain == PLACEHOLDER_DOMAIN:
        failures.append(
            f"{CONFIG_RELATIVE}:1: Replace the placeholder domain before "
            "enabling the download instead."
        )
    if manifest.get("download_enabled") is True and not gate_open(config_source):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Keep the manifest download disabled until "
            "the launch gate in docs/RELEASE_CHECKLIST.md is complete instead."
        )
    return failures


def check_page_shell(relative: str, source: str) -> list[str]:
    failures: list[str] = []
    requirements = (
        ('<html lang="en">', "Declare the page language instead."),
        ('<meta name="viewport"', "Add the responsive viewport meta instead."),
        ("<title>", "Give the page a title instead."),
        ('<a class="skip-link" href="#main">', "Add a skip link instead."),
        ('<main id="main">', "Wrap the content in one main landmark instead."),
        ('<nav aria-label="Site">', "Label the navigation landmark instead."),
        ('href="terms.html"', "Link the terms of use from every page instead."),
        ('href="privacy.html"', "Link the privacy notice from every page instead."),
    )
    for marker, fix in requirements:
        if marker not in source:
            failures.append(f"{relative}:1: {fix}")
    if source.count("<h1>") != 1:
        failures.append(f"{relative}:1: Keep exactly one h1 per page instead.")
    for marker in PAGE_MARKERS.get(relative, ()):
        if marker not in source:
            failures.append(
                f"{relative}:1: Keep the required guidance {marker!r} instead."
            )
    lowered = source.lower()
    for phrase in FORBIDDEN_DISCLOSURES:
        if phrase in lowered:
            failures.append(
                f"{relative}:1: Describe verification generically as "
                f"additional verification or review instead of {phrase!r}."
            )
    return failures


def check_link_target(
    root: Path, relative: str, target: str, downloads_live: bool
) -> list[str]:
    failures: list[str] = []
    if target.startswith(("http://", "https://", "//")):
        failures.append(
            f"{relative}:1: Keep the site free of external assets and "
            f"trackers instead of linking {target}."
        )
        return failures
    if target.endswith(".exe") and not downloads_live:
        failures.append(
            f"{relative}:1: Keep installer links disabled until the "
            "launch gate is complete instead."
        )
    path_part, _, fragment = target.partition("#")
    destination = (root / "site" / path_part) if path_part else (root / relative)
    if path_part and not destination.exists():
        failures.append(
            f"{relative}:1: Point the link at an existing site file "
            f"instead of {target}."
        )
    elif fragment and f'id="{fragment}"' not in destination.read_text(encoding="utf-8"):
        failures.append(
            f"{relative}:1: Point the fragment at an existing id instead of {target}."
        )
    return failures


def check_page_links(
    root: Path, relative: str, source: str, downloads_live: bool
) -> list[str]:
    return [
        failure
        for target in LINK_ATTRIBUTE.findall(source)
        for failure in check_link_target(root, relative, target, downloads_live)
    ]


def check_pages(
    root: Path, manifest: dict[str, object], config_source: str
) -> list[str]:
    failures: list[str] = []
    downloads_live = gate_open(config_source) and (
        manifest.get("download_enabled") is True
    )
    for relative in PAGE_MARKERS:
        source = read_text(root, relative, failures)
        if not source:
            continue
        failures.extend(check_page_shell(relative, source))
        failures.extend(check_page_links(root, relative, source, downloads_live))
        if "<script>" in source or 'style="' in source:
            failures.append(
                f"{relative}:1: Keep scripts and styles in assets/ so the "
                "content security policy can stay strict instead."
            )
    index = read_text(root, "site/index.html", failures)
    filename = manifest.get("installer_filename")
    if isinstance(filename, str) and f"Get-FileHash .\\{filename}" not in index:
        failures.append(
            "site/index.html:1: Show the Get-FileHash command for the "
            "manifest installer filename instead."
        )
    return failures


def check_assets(root: Path) -> list[str]:
    failures: list[str] = []
    css = read_text(root, "site/assets/site.css", failures)
    failures.extend(
        marker_failures(
            "site/assets/site.css",
            css,
            (":focus-visible", "prefers-reduced-motion", "@media (max-width:"),
            "accessibility rule",
        )
    )
    if "http" in css:
        failures.append(
            "site/assets/site.css:1: Keep the stylesheet free of external "
            "fonts and assets instead."
        )
    headers = read_text(root, "site/_headers", failures)
    failures.extend(
        marker_failures(
            "site/_headers",
            headers,
            (
                "Content-Security-Policy: default-src 'self'",
                "object-src 'none'",
                "Strict-Transport-Security: max-age=",
                "Permissions-Policy: camera=()",
                "nosniff",
            ),
            "header",
        )
    )
    checklist = read_text(root, "docs/RELEASE_CHECKLIST.md", failures)
    failures.extend(
        marker_failures(
            "docs/RELEASE_CHECKLIST.md",
            checklist,
            CHECKLIST_MARKERS,
            "launch gate step",
        )
    )
    return failures
