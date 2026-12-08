APP_NAME = "Claims Mailer"
LOGIN_TITLE = "Sign in"
LOGIN_HEADING = "Sign in"
EMAIL_LABEL = "Email"
SEND_CODE_BUTTON = "Send me a code"
CODE_LABEL = "Code"
SIGN_IN_BUTTON = "Sign in"
SIGN_OUT_BUTTON = "Sign out"
GENERIC_CODE_SENT = "If that address is allowed, a code is on its way."
SUSPENDED_MESSAGE = "This account is currently unavailable. Contact your developer."
INVALID_CODE = "That code didn't work."
EXPIRED_CODE = "That code has expired. Send a new code and try again."
CSRF_ERROR = "This form has expired. Reload the page and try again."
ERROR_TITLE = "Something went wrong"
ERROR_BODY = "We could not finish that. Try again in a moment."
NOT_FOUND_BODY = "That page could not be found."
ERROR_SUMMARY_HEADING = "There is a problem"
HOME_HEADING = "Home"
HOME_STATUS_LABEL = "Account status"
HOME_STATUS_ACTIVE = "Active"
HOME_NEXT_STEPS = "Your message and list tools will appear here."
STATUS_LINK = "Status"
STEP_ONE = "1 Template & list"
STEP_TWO = "2 Review & schedule"
STEP_THREE = "Dashboard"
HOME_LINK = "Go to the home page"
RESEND_BUTTON = "Send a new code"


def code_heading(digits: int) -> str:
    return f"Enter the {digits}-digit code we emailed you"


def resend_text(cooldown_seconds: int) -> str:
    return (
        f"Didn't get it? Send a new code (available after {cooldown_seconds} seconds)."
    )


def wrong_code(attempts_left: int) -> str:
    word = "try" if attempts_left == 1 else "tries"
    return f"That code didn't work. {attempts_left} {word} left."


def locked(retry_minutes: int) -> str:
    word = "minute" if retry_minutes == 1 else "minutes"
    return f"Too many tries. Try again in {retry_minutes} {word}."


def reference_text(reference_id: str) -> str:
    return f"Reference: {reference_id}"


def signed_in_as(email: str) -> str:
    return f"You are signed in as {email}."
