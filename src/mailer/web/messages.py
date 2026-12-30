from mailer.domain.import_types import SkippedRow
from mailer.web.messages_copy import (
    ACTION_COL,
    ACTOR_COL,
    ADMIN_HEADING,
    ADMIN_INVALID,
    ADMIN_LOGIN_HEADING,
    ADMIN_NOTICES,
    ADMIN_TITLE,
    AUDIT_HEADING,
    CAMPAIGN_STATUS_LABELS,
    CAMPAIGNS_HEADING,
    CREATED_COL,
    DETAIL_COL,
    LICENSE_ACTIVE,
    LICENSE_LABEL,
    LICENSE_SUSPENDED,
    NAME_COL,
    PASSWORD_LABEL,
    PROVIDER_REASONS,
    REASON_LABEL,
    RECIPIENT_STATUS_LABELS,
    RECIPIENTS_COL,
    RESTORE_BUTTON,
    RESTORE_CONFIRM_BODY,
    RESTORE_CONFIRM_HEADING,
    SKIP_REASON_LABELS,
    STATUS_ATTENTION,
    STATUS_HEADING,
    STATUS_INTRO,
    STATUS_LABELS,
    STATUS_OK,
    STATUS_TEXTS,
    SUPPRESSION_COUNT_LABEL,
    SUPPRESSION_REASON_LABELS,
    SUSPEND_BUTTON,
    SUSPEND_CONFIRM_BODY,
    SUSPEND_CONFIRM_HEADING,
    WHEN_COL,
    admin_notice_text,
    campaign_status_label,
    cancel_body,
    cancel_heading,
    config_not_ready,
    import_error,
    license_changed_text,
    pause_body,
    pause_heading,
    provider_reason,
    recipient_status_label,
    resume_body,
    resume_heading,
    schedule_button,
    schedule_confirm_body,
    schedule_confirm_heading,
    schedule_summary,
    showing_range,
    status_fix,
    status_label,
    status_text,
    suppression_reason_label,
    template_error,
    unknown_placeholder_text,
)
from mailer.web.messages_sandbox import SANDBOX_TEST_BANNER, sandbox_block_text
from mailer.web.messages_screening import (
    IMPERSONATION_HEADING as IMPERSONATION_HEADING,
)
from mailer.web.messages_screening import (
    campaign_screening_error as campaign_screening_error,
)
from mailer.web.messages_settings import SETTINGS_FIELD_LABELS, settings_field_error

__all__ = [
    "ACTION_COL",
    "ACTOR_COL",
    "ADMIN_HEADING",
    "ADMIN_INVALID",
    "ADMIN_LOGIN_HEADING",
    "ADMIN_NOTICES",
    "ADMIN_TITLE",
    "AUDIT_HEADING",
    "CAMPAIGN_STATUS_LABELS",
    "CAMPAIGNS_HEADING",
    "CREATED_COL",
    "DETAIL_COL",
    "LICENSE_ACTIVE",
    "LICENSE_LABEL",
    "LICENSE_SUSPENDED",
    "NAME_COL",
    "PASSWORD_LABEL",
    "PROVIDER_REASONS",
    "REASON_LABEL",
    "RECIPIENT_STATUS_LABELS",
    "RECIPIENTS_COL",
    "RESTORE_BUTTON",
    "RESTORE_CONFIRM_BODY",
    "RESTORE_CONFIRM_HEADING",
    "SETTINGS_FIELD_LABELS",
    "SKIP_REASON_LABELS",
    "STATUS_ATTENTION",
    "STATUS_HEADING",
    "STATUS_INTRO",
    "STATUS_LABELS",
    "STATUS_OK",
    "STATUS_TEXTS",
    "SUPPRESSION_COUNT_LABEL",
    "SUPPRESSION_REASON_LABELS",
    "SUSPEND_BUTTON",
    "SUSPEND_CONFIRM_BODY",
    "SUSPEND_CONFIRM_HEADING",
    "WHEN_COL",
    "admin_notice_text",
    "campaign_status_label",
    "cancel_body",
    "cancel_heading",
    "SANDBOX_TEST_BANNER",
    "config_not_ready",
    "import_error",
    "license_changed_text",
    "pause_body",
    "pause_heading",
    "provider_reason",
    "recipient_status_label",
    "resume_body",
    "resume_heading",
    "schedule_button",
    "schedule_confirm_body",
    "schedule_confirm_heading",
    "sandbox_block_text",
    "schedule_summary",
    "settings_field_error",
    "showing_range",
    "status_fix",
    "status_label",
    "status_text",
    "suppression_reason_label",
    "template_error",
    "unknown_placeholder_text",
]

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
TOO_LARGE_BODY = (
    "That file or form was too large to accept. "
    "Split the file or shorten the text, then try again."
)
ERROR_SUMMARY_HEADING = "There is a problem"
STATUS_LINK = "Status"
SETTINGS_LINK = "Settings"
SES_SETUP_LINK = "SES setup"
SUPPRESSION_LINK = "Suppression list"
TEMPLATE_LINK = "Template & list"
REVIEW_LINK = "Review & schedule"
DASHBOARD_LINK = "Dashboard"
NAV_SENDING_LABEL = "Sending"
NAV_OVERSIGHT_LABEL = "Oversight"
NAV_SETUP_LABEL = "Setup"
HOME_LINK = "Go to the home page"
RESEND_BUTTON = "Send a new code"

NOTICES = {
    "scheduled": "Your emails are scheduled. Sent spread over the sending window.",
    "sending_now": "Sending now. Your emails will go out straight away.",
    "paused": "Sending paused.",
    "resumed": "Sending has resumed. Remaining emails use the available time.",
    "cancelled": "The campaign was cancelled. No more emails from it will be sent.",
    "resolved_sent": "Marked as sent.",
    "resolved_again": "It will be sent again at its new scheduled time.",
    "template_saved": "Your message was saved.",
    "template_reset": "Your message was reset to the default.",
    "settings_saved": "Your settings were saved.",
    "backup_restored": (
        "Your encrypted backup was restored. Scheduled campaigns are paused."
    ),
}

NOTICE_ERRORS = {
    "need_list": "Upload a list first, then continue to review.",
    "empty_list": "That list has no addresses to email. Choose a different file.",
    "schedule_unplaced": (
        "There isn't room to send all of these emails. Split the list and try again."
    ),
    "schedule_failed": (
        "The campaign could not be scheduled. Check the list and try again."
    ),
    "sandbox_blocked": "Blocked in sandbox test mode: verified only, up to 10.",
    "sending_locked": (
        "Sending stays locked until your account verification is approved. "
        "Your list is saved as a draft; schedule it after approval."
    ),
    "not_cancellable": "That campaign can't be cancelled now.",
    "resolve_failed": (
        "That item could not be updated. Reload the dashboard and try again."
    ),
    "resolve_cancelled": (
        "This campaign was cancelled, so the email can't be sent again. "
        "Mark it as sent if it went out."
    ),
}

DASHBOARD_HEADING = "Dashboard"
EMPTY_TEXT = "Nothing scheduled. Start with step 1."
DRAFT_READY_TEXT = "You have a list ready. Continue to review to schedule it."
CONTINUE_REVIEW = "Continue to review"
START_BUTTON = "Start with step 1"
TODAY_HEADING = "Today"
OVERALL_HEADING = "Current campaign"
NEXT_SEND_LABEL = "Next send"
NO_NEXT_SEND = "No sends planned"
SCHEDULE_HEADING = "Schedule (today)"
NEXT_SENDS_HEADING = "Next send times"
TIMELINE_LABEL = "Today's sending progress"
RECENT_HEADING = "Recent activity"
NO_RECENT = "No activity yet."
TIME_COL = "Time"
RECIPIENT_COL = "Recipient"
STATUS_COL = "Status"
PAUSE_BUTTON = "Pause sending"
RESUME_BUTTON = "Resume sending"
CANCEL_BUTTON = "Cancel campaign"
NEEDS_REVIEW_HEADING = "Needs review"
NEEDS_REVIEW_QUESTION = "We're not sure this email went out."
SENT_BUTTON = "It was sent"
AGAIN_BUTTON = "Send it again"
FAILED_HEADING = "Failed"
NO_FAILED = "No failed emails."
PAUSED_BANNER = "Sending is paused. Nothing will be sent until you resume."
GUARD_BANNER = (
    "Sending was paused automatically because too many emails couldn't "
    "be delivered or were reported as spam. Check your list, then press "
    "Resume if you want to continue."
)
CONFIGURATION_BANNER = (
    "Sending is paused because the mail provider reported a setup "
    "problem. Check the Status page, fix the problem, then press Resume."
)

STEP1_HEADING = "Step 1 of 2: Your message and your list"
MESSAGE_HEADING = "Your message"
SUBJECT_LABEL = "Subject"
BODY_LABEL = "Message"
PLACEHOLDER_HELP = "Placeholders: {{first_name}} {{last_name}} {{company}}"
RESET_BUTTON = "Reset to default"
SAVE_BUTTON = "Save message"
FOOTER_HEADING = "Always added automatically below your message:"
LIST_HEADING = "Your list"
UPLOAD_LABEL = "Choose a CSV or Excel file"
EXAMPLE_LINK = "Download example file"
UPLOAD_BUTTON = "Upload list"
REPORT_HEADING = "List checked"
NO_PEOPLE = "No people will be emailed from this file."
SKIPPED_DOWNLOAD = "Download the list of skipped rows"
CONTINUE_BUTTON = "Continue to review"
DIFFERENT_FILE = "Choose a different file"

STEP2_HEADING = "Step 2 of 2: Review and schedule"
PREVIEW_HEADING = "Preview (as the first recipient will see it)"
FROM_LABEL = "From"
REPLY_TO_LABEL = "Reply-to"
TO_LABEL = "To"
WHAT_HEADING = "What will happen"
DAY_COL = "Day"
COUNT_COL = "Emails"
FIRST_COL = "First"
LAST_COL = "Last"
RAMP_NOTE = "Today's limit and the new-domain warm-up decide how many go each day."
BACK_BUTTON = "Back"
GO_BACK = "Go back"
UNPLACED_TEXT = (
    "There isn't room to send all of these emails. Split the list and try again."
)
KEEP_CAMPAIGN = "Keep campaign"

SUPPRESSION_HEADING = "Suppression list"
SUPPRESSION_EXPLAIN = (
    "These addresses will never be emailed. This list can't be edited here."
)
SEARCH_LABEL = "Search addresses"
SEARCH_BUTTON = "Search"
EXPORT_BUTTON = "Export CSV"
ADDRESS_COL = "Address"
REASON_COL = "Reason"
DATE_COL = "Date"
SUPPRESSION_EMPTY = "No suppressed addresses match."
PREVIOUS_PAGE = "Previous"
NEXT_PAGE = "Next"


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


def notice_text(key: str) -> str:
    return NOTICES.get(key, "")


def notice_error_text(key: str) -> str:
    return NOTICE_ERRORS.get(key, "")


def people_will_be_emailed(count: int) -> str:
    if count == 1:
        return "1 person will be emailed."
    return f"{count} people will be emailed."


def skipped_summary(skipped: tuple[SkippedRow, ...]) -> str:
    if not skipped:
        return "No rows were skipped."
    parts = []
    for reason, labels in SKIP_REASON_LABELS.items():
        count = sum(1 for row in skipped if row.reason is reason)
        if count:
            parts.append(f"{count} {labels[0] if count == 1 else labels[1]}")
    return f"{len(skipped)} skipped: {', '.join(parts)}."


def list_split(cold: int, opt_in: int) -> str:
    return f"{cold} cold, {opt_in} opted in."


def upload_help(limit: int) -> str:
    return (
        "Required column: email. Optional: first_name, last_name, company, "
        f"list_type (cold or opt_in). Up to {limit} people."
    )


def footer_lines(company_name: str, postal_address: str) -> tuple[str, ...]:
    return (company_name, postal_address, "Unsubscribe link")


SETTINGS_HEADING = "Settings"
SETTINGS_INTRO = (
    "These details are used for every email you send. Changes apply to the "
    "next emails that go out; emails already sent do not change."
)
SETTINGS_BUSINESS_HEADING = "Your business"
SETTINGS_SENDER_HEADING = "Sender"
SETTINGS_LIMIT_HEADING = "Sending limit"
SETTINGS_SES_HEADING = "Amazon SES"
SETTINGS_SES_INTRO = (
    "You send through your own Amazon SES account. The secret is stored on "
    "this computer only and is never shown again."
)
BUSINESS_DOMAIN_HELP = (
    "For example example.com. Your from address must use this domain."
)
DAILY_CAP_HELP = (
    "At most 300 per day. A new domain still warms up gradually below this limit."
)
SES_SECRET_HELP = "Leave blank to keep the secret already saved."
SES_SECRET_STORED = "A secret is saved on this computer."
SES_SECRET_MISSING = "No secret is saved yet."
REMOVE_SECRET_LABEL = "Remove the saved secret"
SAVE_SETTINGS_BUTTON = "Save settings"
SETTINGS_NOT_CONFIGURED = (
    "Sending settings have not been saved yet. Fill this in and save before "
    "scheduling a campaign."
)
