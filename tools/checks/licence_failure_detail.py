from pathlib import Path

MESSAGES = "src/mailer/web/messages_setup.py"
REQUIRED_DETAILS = (
    "license_not_yet_valid",
    "bad_signature",
    "malformed_token",
    "malformed_payload",
    "wrong_domain",
    "wrong_account",
    "license_expired",
    "license_lifetime_out_of_range",
    "license_key_changed",
    "unauthorized",
    "rate_limited",
    "not_approved",
    "activation_notice_pending",
)
MESSAGE = (
    "Map every licence failure detail to a specific user message in "
    "LICENCE_FAILURE_DETAILS; a generic retry notice hides the root cause "
    "when the server issued a licence the desktop rejected."
)


def inspect_source(path: Path, root: Path) -> list[str]:
    if path != root / MESSAGES:
        return []
    source = path.read_text(encoding="utf-8")
    failures = [
        f"{MESSAGES}: missing licence failure detail {detail}: {MESSAGE}"
        for detail in REQUIRED_DETAILS
        if f'"{detail}"' not in source
    ]
    if "LICENCE_FAILURE_DETAILS[state.detail]" not in source:
        failures.append(f"{MESSAGES}: check_result_page must use the detail map")
    return failures


def check(root: Path) -> list[str]:
    return inspect_source(root / MESSAGES, root)
