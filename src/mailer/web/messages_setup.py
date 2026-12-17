from mailer.domain.account import GateKind, GateState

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
ACCOUNT_ID_LABEL = "Account ID"
ACCOUNT_ID_HELP = (
    "From your signup confirmation. Leave blank on this computer if you signed up here."
)
SEND_LOGIN_CODE_BUTTON = "Email me a login code"
CODE_HEADING = "Enter the code we emailed you"
CODE_LABEL = "6-digit code"
VERIFY_BUTTON = "Verify"
CHECK_BUTTON = "Check verification again"
CONTINUE_BUTTON = "Continue to the app"
SETTINGS_BUTTON = "Continue to sending settings"
SIGN_OUT_ACCOUNT_BUTTON = "Use a different account"
DOCUMENTS_HEADING = "Documents we need from you"
DOCUMENTS_INTRO = (
    "Your account needs a manual check before it can send. "
    "Upload each document below; a person reviews them before any licence is issued."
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
    "We could not reach the account service. Check your internet connection "
    "and try again. Sending stays off until your licence is confirmed."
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
        GateKind.PENDING_REVIEW: "Your account is being reviewed",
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
            "Sending is off while we review your account. "
            "Upload the documents on the Account page if you have not already."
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
        "We could not find the DNS TXT record yet. Add it, wait a little, "
        "then check again."
    ),
    "rate_limited": "Too many tries. Wait a few minutes and try again.",
}


def error_text(code: str, message: str) -> str:
    known = ERROR_TEXTS.get(code)
    if known is not None:
        return known
    if message:
        return message
    return "Something went wrong. Try again in a moment."
