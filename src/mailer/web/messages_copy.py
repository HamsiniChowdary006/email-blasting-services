from mailer.application.campaigns_types import TemplateFailure
from mailer.domain.import_types import ImportFailure, ImportFileErrorKind, SkipReason
from mailer.domain.records import CampaignStatus, SuppressionReason
from mailer.domain.rendering import RenderErrorKind
from mailer.domain.states import RecipientStatus
from mailer.web.messages_screening import template_screening_error

STATUS_HEADING = "Status"
STATUS_OK = "OK"
STATUS_ATTENTION = "Needs attention"
STATUS_INTRO = "Each item must be OK before real sending works as expected."

ADMIN_TITLE = "Developer admin"
ADMIN_HEADING = "Developer admin"
ADMIN_LOGIN_HEADING = "Developer sign in"
PASSWORD_LABEL = "Password"
ADMIN_INVALID = "That password didn't work."
LICENSE_LABEL = "License"
LICENSE_ACTIVE = "Active"
LICENSE_SUSPENDED = "Suspended"
SUSPEND_BUTTON = "Suspend client access"
RESTORE_BUTTON = "Restore client access"
REASON_LABEL = "Reason (kept in the audit log)"
SUSPEND_CONFIRM_HEADING = "Suspend client access?"
SUSPEND_CONFIRM_BODY = (
    "The client will be signed out, will not be able to sign in, and all "
    "sending will stop immediately. You can restore access at any time."
)
RESTORE_CONFIRM_HEADING = "Restore client access?"
RESTORE_CONFIRM_BODY = (
    "The client will be able to sign in again and sending can resume."
)
AUDIT_HEADING = "Audit log"
CAMPAIGNS_HEADING = "Recent campaigns"
SUPPRESSION_COUNT_LABEL = "Suppressed addresses"
WHEN_COL = "When"
ACTOR_COL = "Actor"
ACTION_COL = "Action"
DETAIL_COL = "Detail"
NAME_COL = "Name"
RECIPIENTS_COL = "Recipients"
CREATED_COL = "Created"
ADMIN_NOTICES = {
    "suspended": "Client access is suspended. Sending has stopped.",
    "restored": "Client access is restored.",
}


STATUS_LABELS = {
    "configuration": "Configuration valid",
    "sender_verified": "Sender verified",
    "sending_approved": "Sending approved by the email provider",
    "authentication_records": "Authentication records found",
    "worker_running": "Background sender running",
    "last_backup": "Last backup",
}

STATUS_TEXTS = {
    ("configuration", "ok"): ("Settings loaded.", ""),
    ("configuration", "invalid"): (
        "A setting is missing or invalid.",
        "Check the server settings, then restart the app.",
    ),
    ("configuration", "not_configured"): (
        "Sending settings have not been saved yet.",
        "Open Settings and save your sender and mail provider details.",
    ),
    ("sender_verified", "verified"): ("The sender address is verified.", ""),
    ("sender_verified", "not_verified"): (
        "The sender address is not verified yet.",
        "Verify the sending domain with your mail provider, then check again.",
    ),
    ("sender_verified", "fake"): (
        "Test mode: the fake mail gateway counts as verified.",
        "",
    ),
    ("sender_verified", "identity_error"): (
        "The sender could not be checked.",
        "Check the mail provider credentials and connection.",
    ),
    ("sending_approved", "approved"): (
        "The mail provider approved production sending.",
        "",
    ),
    ("sending_approved", "sandbox"): (
        "The mail provider account is still in the sandbox. Test sends to "
        "verified addresses only (up to 10) are allowed.",
        "Ask the mail provider for production access before sending real "
        "campaigns to unverified addresses.",
    ),
    ("sending_approved", "sending_disabled"): (
        "Sending is turned off for this account.",
        "Check the mail provider account status.",
    ),
    ("sending_approved", "fake"): (
        "Test mode: the fake mail gateway counts as approved.",
        "",
    ),
    ("sending_approved", "account_error"): (
        "The account could not be checked.",
        "Check the mail provider credentials and connection.",
    ),
    ("authentication_records", "dkim_ok"): (
        "DKIM authentication is in place. SPF and DMARC are covered in the runbook.",
        "",
    ),
    ("authentication_records", "dkim_missing"): (
        "DKIM authentication was not found.",
        "Add the DKIM records from your mail provider to DNS, then check again.",
    ),
    ("authentication_records", "fake"): (
        "Test mode: authentication records are not checked.",
        "",
    ),
    ("authentication_records", "identity_error"): (
        "Authentication could not be checked.",
        "Check the mail provider credentials and connection.",
    ),
    ("worker_running", "ok"): ("The background sender is running.", ""),
    ("worker_running", "worker_stale"): (
        "The background sender has stopped reporting.",
        "Restart the app.",
    ),
    ("worker_running", "worker_unknown"): (
        "The background sender has not reported yet.",
        "Wait a moment, then check again. If it stays like this, restart the app.",
    ),
    ("last_backup", "no_backup"): (
        "No backup has been made yet.",
        "No backup yet — copy the database file as RUNBOOK describes.",
    ),
}


def admin_notice_text(key: str) -> str:
    return ADMIN_NOTICES.get(key, "")


def status_label(key: str) -> str:
    return STATUS_LABELS.get(key, key)


def status_text(key: str, detail: str, at_text: str = "") -> tuple[str, str]:
    if key == "last_backup" and detail == "ok":
        return (f"Last backup: {at_text}.", "")
    return STATUS_TEXTS.get((key, detail), ("", ""))


def status_fix(key: str, detail: str) -> str:
    return status_text(key, detail)[1]


def license_changed_text(at_text: str) -> str:
    return f"Last changed: {at_text}."


SKIP_REASON_LABELS = {
    SkipReason.INVALID_EMAIL: ("invalid address", "invalid addresses"),
    SkipReason.DUPLICATE: ("duplicate", "duplicates"),
    SkipReason.SUPPRESSED: (
        "previously unsubscribed or suppressed",
        "previously unsubscribed or suppressed",
    ),
    SkipReason.INVALID_LIST_TYPE: ("unknown list type", "unknown list types"),
    SkipReason.FIELD_TOO_LONG: ("field that was too long", "fields that were too long"),
    SkipReason.MALFORMED_ROW: (
        "row that could not be read",
        "rows that could not be read",
    ),
}

RECIPIENT_STATUS_LABELS = {
    RecipientStatus.PENDING: "Waiting",
    RecipientStatus.SCHEDULED: "Scheduled",
    RecipientStatus.SENDING: "Sending",
    RecipientStatus.SENT: "Sent",
    RecipientStatus.SUPPRESSED: "Suppressed",
    RecipientStatus.CANCELLED: "Cancelled",
    RecipientStatus.FAILED: "Failed",
    RecipientStatus.NEEDS_REVIEW: "Needs review",
    RecipientStatus.BOUNCED: "Bounced",
    RecipientStatus.COMPLAINED: "Reported as spam",
}

CAMPAIGN_STATUS_LABELS = {
    CampaignStatus.DRAFT: "Draft",
    CampaignStatus.SCHEDULED: "Scheduled",
    CampaignStatus.PAUSED: "Paused",
    CampaignStatus.COMPLETED: "Completed",
    CampaignStatus.CANCELLED: "Cancelled",
}

SUPPRESSION_REASON_LABELS = {
    SuppressionReason.UNSUBSCRIBED: "Unsubscribed",
    SuppressionReason.HARD_BOUNCE: "Bounced",
    SuppressionReason.COMPLAINT: "Reported as spam",
    SuppressionReason.MANUAL: "Added manually",
}

PROVIDER_REASONS = {
    "MessageRejected": "The mail provider rejected this address.",
    "InvalidDestination": "Address doesn't exist.",
    "InvalidParameterValue": "The address could not be used.",
    "InvalidParameter": "The address could not be used.",
    "MailboxFull": "Mailbox full.",
    "InvalidMessageContent": "The message could not be prepared.",
    "unknown_placeholder": "The message could not be prepared.",
    "malformed_placeholder": "The message could not be prepared.",
    "empty_subject": "The message could not be prepared.",
    "empty_body": "The message could not be prepared.",
    "subject_header_injection": "The message could not be prepared.",
    "missing_postal_address": "The message could not be prepared.",
    "missing_company_name": "The message could not be prepared.",
    "invalid_unsubscribe_url": "The message could not be prepared.",
}


def recipient_status_label(status: RecipientStatus) -> str:
    return RECIPIENT_STATUS_LABELS[status]


def campaign_status_label(status: CampaignStatus) -> str:
    return CAMPAIGN_STATUS_LABELS[status]


def suppression_reason_label(reason: SuppressionReason) -> str:
    return SUPPRESSION_REASON_LABELS[reason]


def provider_reason(code: str | None) -> str:
    if code is None:
        return "Couldn't be delivered."
    return PROVIDER_REASONS.get(code, "Couldn't be delivered.")


TEMPLATE_ERROR_TEXTS = {
    RenderErrorKind.MALFORMED_PLACEHOLDER: (
        "A placeholder is written incorrectly. Use {{first_name}}, "
        "{{last_name}} or {{company}}."
    ),
    RenderErrorKind.EMPTY_SUBJECT: "Add a subject.",
    RenderErrorKind.EMPTY_BODY: "Add a message.",
    RenderErrorKind.SUBJECT_HEADER_INJECTION: ("The subject must be a single line."),
}


def template_error(failure: TemplateFailure) -> str:
    if failure.screening:
        return template_screening_error(failure.screening)
    if failure.kind is RenderErrorKind.UNKNOWN_PLACEHOLDER:
        return unknown_placeholder_text(failure)
    if failure.kind is None:
        return "The message could not be saved."
    return TEMPLATE_ERROR_TEXTS.get(failure.kind, "The message could not be saved.")


def unknown_placeholder_text(failure: TemplateFailure) -> str:
    shown = "{{" + failure.placeholder + "}}"
    if failure.suggestion is not None:
        return (
            f"{shown} isn't a known placeholder. Did you mean "
            f"{{{{{failure.suggestion}}}}}?"
        )
    return (
        f"{shown} isn't a known placeholder. Use {{{{first_name}}}}, "
        f"{{{{last_name}}}} or {{{{company}}}}."
    )


IMPORT_STATIC_ERRORS = {
    ImportFileErrorKind.EMPTY_FILE: (
        "That file is empty. Choose a file with a header row and at least one address."
    ),
    ImportFileErrorKind.UNSUPPORTED_FORMAT: (
        "That file type isn't supported. Use a CSV or Excel (.xlsx) file."
    ),
    ImportFileErrorKind.FILE_TOO_LARGE: (
        "That file is too large. Split it into smaller files and try again."
    ),
    ImportFileErrorKind.TOO_MANY_ROWS: (
        "That file has too many rows. Split it and upload it again."
    ),
    ImportFileErrorKind.DUPLICATE_HEADER: (
        "That file has the same column twice. Remove the duplicate "
        "column and try again."
    ),
}

IMPORT_READ_ERROR = (
    "That file could not be read. Check it opens as a spreadsheet, then try again."
)


def import_error(failure: ImportFailure, limit: int) -> str:
    kind = failure.kind
    if kind is ImportFileErrorKind.TOO_MANY_VALID_ROWS:
        return (
            f"This file has {failure.valid_count} valid addresses. The "
            f"limit is {limit}. Split the file and upload it again."
        )
    if kind is ImportFileErrorKind.MISSING_EMAIL_COLUMN:
        found = ", ".join(failure.found_headers) if failure.found_headers else "none"
        return (
            "That file doesn't have an email column. Columns found: "
            f"{found}. Add an email column and try again."
        )
    return IMPORT_STATIC_ERRORS.get(kind, IMPORT_READ_ERROR)


def schedule_summary(total: int, window_text: str) -> str:
    return f"{total} emails will be sent individually, spread between {window_text}."


def schedule_button(total: int) -> str:
    return f"Schedule {total} emails"


def send_now_button(total: int) -> str:
    return f"Send {total} emails now"


SEND_NOW_NOTE = (
    "Send now starts straight away. Schedule spreads emails at paced "
    "times across the sending window."
)


def send_now_confirm_heading(total: int) -> str:
    return f"Send {total} emails now?"


SEND_NOW_CONFIRM_BODY = (
    "They will start sending straight away, within today's limit. "
    "You can pause or cancel any time, but you can't edit them."
)


def schedule_confirm_heading(total: int) -> str:
    return f"Schedule {total} emails?"


def schedule_confirm_body(days_text: str) -> str:
    return (
        f"They will go out over {days_text}. "
        "You can pause or cancel any time, but you can't edit them."
    )


def cancel_heading() -> str:
    return "Cancel this campaign?"


def cancel_body(name: str, remaining: int) -> str:
    return (
        f'"{name}" will stop. {remaining} emails that have not been sent '
        "will not be sent. Emails already sent stay sent."
    )


def pause_heading() -> str:
    return "Pause sending?"


def pause_body() -> str:
    return (
        "Nothing will be sent until you resume. Scheduled emails keep their "
        "places and will be re-spread when you resume."
    )


def resume_heading() -> str:
    return "Resume sending?"


def resume_body(guard: bool) -> str:
    if guard:
        return (
            "Sending was paused automatically. Resume only if you have checked "
            "your list. The remaining emails will be spread over the rest of "
            "the available time."
        )
    return (
        "The remaining emails will be spread over the rest of the available "
        "time. They will not all go out at once."
    )


def config_not_ready(fix: str) -> str:
    return f"Sending is not ready yet. {fix}"


def showing_range(start: int, end: int, total: int) -> str:
    if total == 0:
        return "Showing 0 of 0."
    return f"Showing {start} to {end} of {total}."
