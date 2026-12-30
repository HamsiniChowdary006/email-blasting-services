from mailer.domain.account import AccountStatus, GateKind, GateState

SETUP_LINK = "Account"
SETUP_TITLE = "Set up your account"
SETUP_HEADING = "Set up your account"
SETUP_INTRO = (
    "Create your account and verify your business before sending. "
    "Sending stays off until your account is approved and licensed."
)
SIGNUP_HEADING = "Create an account"
LOGIN_HEADING = "Already have an account?"
NAME_LABEL = "Your name"
BUSINESS_NAME_LABEL = "Business name"
BUSINESS_EMAIL_LABEL = "Business email"
SENDING_DOMAIN_LABEL = "Sending domain"
SENDING_DOMAIN_HELP = "For example acme.com. You will prove you own this domain."
INTENDED_USE_LABEL = "What will you send?"
CREATE_ACCOUNT_BUTTON = "Create account and email me a code"
TERMS_URL = "https://agentsforyou.co/terms.html"
PRIVACY_URL = "https://agentsforyou.co/privacy.html"
RULES_URL = "https://agentsforyou.co/rules.html"
TERMS_CONSENT_LABEL = "I agree to the"
TERMS_LINK_LABEL = "terms of use"
PRIVACY_LINK_LABEL = "privacy notice"
RULES_LINK_LABEL = "sending rules"
TERMS_CONSENT_REQUIRED = (
    "Agree to the terms of use, privacy notice and sending rules "
    "to create your account."
)
SEND_LOGIN_CODE_BUTTON = "Email me a login code"
CODE_HEADING = "Enter the code we emailed you"
CODE_LABEL = "6-digit code"
VERIFY_BUTTON = "Verify"
CHECK_BUTTON = "Check verification again"
CONTINUE_BUTTON = "Continue to the app"
SETTINGS_BUTTON = "Continue to sending settings"
SIGN_OUT_ACCOUNT_BUTTON = "Use a different account"
DOCUMENTS_HEADING = "Additional documents we need from you"
DOCUMENTS_INTRO = (
    "Upload each document below so we can finish verifying your business. "
    "Sending stays off until verification is complete."
)
IDENTITY_HEADING = "Verify your identity"
IDENTITY_INTRO = (
    "Start here. We will open a secure identity check with Didit, our "
    "verification partner. You will need a government ID and a camera for a quick "
    "liveness check. It usually takes a few minutes. "
    "If more information is needed afterwards, we will ask for it here."
)
START_IDENTITY_BUTTON = "Start identity check"
IDENTITY_READY_HEADING = "Your identity check is ready"
IDENTITY_READY_INTRO = (
    "Open the identity check in a new tab and keep this tab open. "
    "This page updates automatically when verification finishes or "
    "there is a next step."
)
OPEN_IDENTITY_BUTTON = "Open identity check"
VERIFICATION_WAIT_HEADING = "Nothing to do right now"
VERIFICATION_WAIT_INTRO = (
    "There is nothing you need to do right now. This page updates "
    "automatically when there is a next step or your account is "
    "approved. Sending stays off until then."
)
DOCUMENT_KIND_LABEL = "Document type"
DOCUMENT_FILE_LABEL = "Choose a file"
UPLOAD_DOCUMENT_BUTTON = "Upload document"
DOMAIN_PROOF_HEADING = "Prove you own your domain"
DOMAIN_PROOF_INTRO = (
    "Add this DNS TXT record at your domain provider, then check again. "
    "DNS changes can take a while to appear."
)
TXT_NAME_LABEL = "TXT record name"
TXT_VALUE_LABEL = "TXT record value"
ACCOUNT_ID_TEXT = "Your account ID is"
SERVICE_UNREACHABLE = (
    "We could not reach the account service after retrying. It may still be "
    "waking up. Wait a moment, then click Check verification again. "
    "Sending stays off until your licence is confirmed."
)
NOT_CONFIGURED = (
    "The account service is not configured in this app yet, "
    "so account setup is unavailable."
)
CODE_SENT = "If that account exists, a code is on its way to its business email."
DOCUMENT_UPLOADED = (
    "Document uploaded. We will review it before approving your account."
)


def gate_heading(state: GateState) -> str:
    headings = {
        GateKind.NOT_SIGNED_IN: "Create your account to get started",
        GateKind.PENDING_EMAIL: "Finish verifying your account",
        GateKind.PENDING_REVIEW: "Verification in progress",
        GateKind.REJECTED: "Your account was not approved",
        GateKind.SUSPENDED: "Your account is suspended",
        GateKind.REVOKED: "Your licence was revoked",
        GateKind.EXPIRED: "Your licence has expired",
        GateKind.INVALID: "Your licence could not be verified",
        GateKind.NO_LICENSE: "Your licence is not active yet",
        GateKind.ACTIVE: "Your account is approved and licensed",
        GateKind.DISABLED: "Account setup is unavailable",
    }
    return headings[state.kind]


def gate_body(state: GateState) -> str:
    bodies = {
        GateKind.NOT_SIGNED_IN: (
            "Sign up below, or log in with the code we email you."
        ),
        GateKind.PENDING_EMAIL: pending_email_body(state),
        GateKind.PENDING_REVIEW: (
            "Sending stays off until verification is complete. "
            "Finish any step shown below."
        ),
        GateKind.REJECTED: (
            "Sending is off. Contact support if you believe this is a mistake."
        ),
        GateKind.SUSPENDED: ("Sending has stopped. Contact support to resolve this."),
        GateKind.REVOKED: ("Sending has stopped. Log in again or contact support."),
        GateKind.EXPIRED: (
            "Sending has stopped. Connect to the internet and check again "
            "to renew your licence."
        ),
        GateKind.INVALID: (
            "Sending has stopped because the stored licence did not verify. "
            "Log in again to get a fresh licence."
        ),
        GateKind.NO_LICENSE: (
            "Your account is approved, but no valid licence is stored on "
            "this computer yet. Check again while online."
        ),
        GateKind.ACTIVE: active_body(state),
        GateKind.DISABLED: NOT_CONFIGURED,
    }
    return bodies[state.kind]


def pending_email_body(state: GateState) -> str:
    profile = state.profile
    if profile is not None and profile.email_verified:
        return (
            "Your email is verified. Prove you own your sending domain "
            "to finish verification."
        )
    return "Enter the code we emailed to your business email."


def active_body(state: GateState) -> str:
    if state.expires_at is None:
        return "Sending is allowed for your verified domain."
    expires = state.expires_at.strftime("%d %b %Y, %H:%M UTC")
    return (
        f"Sending is allowed for your verified domain. "
        f"This licence works offline until {expires} and renews when you are online."
    )


def banner_text(state: GateState) -> str:
    if state.kind in (GateKind.ACTIVE, GateKind.DISABLED):
        return ""
    return f"{gate_heading(state)}. {gate_body(state)}"


ERROR_TEXTS = {
    "unreachable": SERVICE_UNREACHABLE,
    "invalid_code": (
        "That code did not work. Check it and try again, or request a new code."
    ),
    "no_challenge": (
        "That code did not work. Check it and try again, or request a new code."
    ),
    "code_expired": "That code has expired. Request a new code and try again.",
    "email_taken": ("That business email already has an account. Log in instead."),
    "domain_proof_missing": (
        "We checked just now and could not find the DNS TXT record yet. "
        "If you added it, DNS can take a while to appear. Wait a little, "
        "then check again."
    ),
    "domain_proof_lookup_failed": (
        "We could not look up your DNS record just now. Wait a moment and check again."
    ),
    "rate_limited": "Too many tries. Wait a few minutes and try again.",
    "identity_check_disabled": (
        "Identity checks are not available yet. "
        "Upload the documents below if they are shown, then check again later."
    ),
    "identity_provider_unavailable": (
        "The identity check could not be started right now. "
        "Wait a moment and try again. Sending stays off until verification "
        "is complete."
    ),
    "not_in_review": (
        "This account does not need an identity check right now. "
        "Check verification again to see the next step."
    ),
    "email_not_verified": (
        "Verify your business email first, then start the identity check."
    ),
}


def error_text(code: str, message: str) -> str:
    known = ERROR_TEXTS.get(code)
    if known is not None:
        return known
    if message:
        return message
    return "Something went wrong. Try again in a moment."


def setup_labels() -> dict[str, str]:
    return {
        "signup_heading": SIGNUP_HEADING,
        "login_heading": LOGIN_HEADING,
        "name": NAME_LABEL,
        "business_name": BUSINESS_NAME_LABEL,
        "business_email": BUSINESS_EMAIL_LABEL,
        "sending_domain": SENDING_DOMAIN_LABEL,
        "sending_domain_help": SENDING_DOMAIN_HELP,
        "intended_use": INTENDED_USE_LABEL,
        "create_account": CREATE_ACCOUNT_BUTTON,
        "terms_consent": TERMS_CONSENT_LABEL,
        "terms_link": TERMS_LINK_LABEL,
        "privacy_link": PRIVACY_LINK_LABEL,
        "rules_link": RULES_LINK_LABEL,
        "send_login_code": SEND_LOGIN_CODE_BUTTON,
        "code_heading": CODE_HEADING,
        "code": CODE_LABEL,
        "verify": VERIFY_BUTTON,
        "check": CHECK_BUTTON,
        "continue_app": CONTINUE_BUTTON,
        "settings": SETTINGS_BUTTON,
        "sign_out_account": SIGN_OUT_ACCOUNT_BUTTON,
        "identity_heading": IDENTITY_HEADING,
        "identity_intro": IDENTITY_INTRO,
        "start_identity": START_IDENTITY_BUTTON,
        "identity_ready_heading": IDENTITY_READY_HEADING,
        "identity_ready_intro": IDENTITY_READY_INTRO,
        "open_identity": OPEN_IDENTITY_BUTTON,
        "verification_wait_heading": VERIFICATION_WAIT_HEADING,
        "verification_wait_intro": VERIFICATION_WAIT_INTRO,
        "documents_heading": DOCUMENTS_HEADING,
        "documents_intro": DOCUMENTS_INTRO,
        "document_kind": DOCUMENT_KIND_LABEL,
        "document_file": DOCUMENT_FILE_LABEL,
        "upload_document": UPLOAD_DOCUMENT_BUTTON,
        "domain_proof_heading": DOMAIN_PROOF_HEADING,
        "domain_proof_intro": DOMAIN_PROOF_INTRO,
        "txt_name": TXT_NAME_LABEL,
        "txt_value": TXT_VALUE_LABEL,
    }


DOMAIN_VERIFIED_NOTICE = (
    "Domain verified. Your domain proof is complete; finish any next step shown below."
)
CHECKLIST_HEADING = "Verification checklist"


def verification_checklist(state: GateState) -> list[dict[str, str]]:
    profile = state.profile
    if profile is None:
        return []
    return [
        checklist_step("Email", profile.email_verified, "Verified", "Pending"),
        checklist_step(
            "Domain proof",
            profile.domain_verified,
            "Verified",
            "Pending",
        ),
        identity_step(state),
    ]


def checklist_step(
    label: str, done: bool, done_text: str, pending_text: str
) -> dict[str, str]:
    return {
        "label": label,
        "status": done_text if done else pending_text,
        "mark": "✓" if done else "○",
        "css_class": "step-done" if done else "step-pending",
    }


def identity_step(state: GateState) -> dict[str, str]:
    profile = state.profile
    if profile is not None and profile.status is AccountStatus.APPROVED:
        return checklist_step("Identity", True, "Verified", "Next")
    if profile is not None and profile.domain_verified:
        return checklist_step("Identity", False, "Verified", "Next")
    return checklist_step("Identity", False, "Verified", "After domain proof")


LICENCE_ACTIVE_NOTICE = "Licence active. Sending is allowed for your verified domain."
LICENCE_RETRY_ERROR = (
    "Your account is approved, but we could not fetch your licence just now. "
    "Wait a moment, then click Check verification again."
)
LICENCE_FAILURE_DETAILS = {
    "license_not_yet_valid": (
        "Your account is approved and a licence was issued, but this "
        "computer's clock is behind the server clock, so the licence is "
        "not valid yet here. Turn on automatic date and time in Windows, "
        "then click Check verification again. "
        "(license_not_yet_valid)"
    ),
    "bad_signature": (
        "Your account is approved and a licence was issued, but its "
        "signature did not verify on this computer, so sending stays off. "
        "Click Check verification again; if this repeats, contact support "
        "with this code. (bad_signature)"
    ),
    "malformed_token": (
        "Your account is approved, but the licence received was malformed, "
        "so sending stays off. Click Check verification again; if this "
        "repeats, contact support with this code. (malformed_token)"
    ),
    "malformed_payload": (
        "Your account is approved, but the licence received was malformed, "
        "so sending stays off. Click Check verification again; if this "
        "repeats, contact support with this code. (malformed_payload)"
    ),
    "wrong_domain": (
        "Your account is approved, but the licence issued is for a "
        "different sending domain, so sending stays off. Contact support "
        "with this code. (wrong_domain)"
    ),
    "wrong_account": (
        "Your account is approved, but the licence issued is for a "
        "different account, so sending stays off. Contact support with "
        "this code. (wrong_account)"
    ),
    "license_expired": (
        "Your account is approved, but the licence received had already "
        "expired. Check this computer's date and time, then click Check "
        "verification again. (license_expired)"
    ),
    "license_lifetime_out_of_range": (
        "Your account is approved, but the licence received had an invalid "
        "lifetime, so sending stays off. Contact support with this code. "
        "(license_lifetime_out_of_range)"
    ),
    "license_key_changed": (
        "Your account is approved, but the licence signing key changed and "
        "the new licence did not verify, so sending stays off. Click Check "
        "verification again; if this repeats, contact support with this "
        "code. (license_key_changed)"
    ),
    "unauthorized": (
        "Your account is approved, but this computer's account sign-in was "
        "refused when fetching the licence. Use a different account to sign "
        "in again. (unauthorized)"
    ),
    "rate_limited": (
        "Your account is approved, but licence fetching is rate limited "
        "right now. Wait a few minutes, then click Check verification "
        "again. (rate_limited)"
    ),
    "activation_notice_pending": (
        "Verification is still in progress. Sending stays off until "
        "verification is complete."
    ),
    "not_approved": (
        "The account service says this account is not approved for a "
        "licence yet. (not_approved)"
    ),
}


def check_result_page(state: GateState) -> tuple[str, str]:
    profile = state.profile
    if state.kind is GateKind.ACTIVE:
        return "", LICENCE_ACTIVE_NOTICE
    error = check_error(state)
    if error:
        return error, ""
    if profile is not None and profile.domain_verified:
        return "", DOMAIN_VERIFIED_NOTICE
    return "", ""


def check_error(state: GateState) -> str:
    if state.detail in ("domain_proof_missing", "domain_proof_lookup_failed"):
        return error_text(state.detail, "")
    if state.detail == "unreachable":
        return SERVICE_UNREACHABLE
    if state.detail in LICENCE_FAILURE_DETAILS:
        return LICENCE_FAILURE_DETAILS[state.detail]
    if state.kind is GateKind.NO_LICENSE:
        return LICENCE_RETRY_ERROR
    return ""
