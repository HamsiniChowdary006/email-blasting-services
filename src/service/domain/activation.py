from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from service.domain.records import AccountId, AccountStatus


class ActivationStatus(Enum):
    PENDING = "Pending"
    INCOMPLETE = "Incomplete"
    APPROVED = "Approved"
    NOT_APPROVED = "Not Approved"


class ChecklistItem(Enum):
    AWS_ACCOUNT_NAME = "aws_account_name"
    BUSINESS_REGISTRATION_MATCH = "business_registration_match"
    AUTHORISATIONS = "authorisations"
    BRANDING_AUTHORISATION = "branding_authorisation"
    LIST_SOURCE = "list_source"
    LIST_CONSENT_RECORDS = "list_consent_records"
    SAMPLE_EMAIL = "sample_email"
    SUBJECT_LINE = "subject_line"
    LANDING_PAGE = "landing_page"
    SIGNUP_FORM = "signup_form"
    REPLY_MAILBOX_TEST = "reply_mailbox_test"
    DECLARATIONS_SIGNED = "declarations_signed"
    MISMATCH_CORRECTION = "mismatch_correction"


CHECKLIST_LABELS: dict[ChecklistItem, str] = {
    ChecklistItem.AWS_ACCOUNT_NAME: (
        "AWS account name matches the applicant (screenshot checked)"
    ),
    ChecklistItem.BUSINESS_REGISTRATION_MATCH: (
        "Business registration matches the business name and domain"
    ),
    ChecklistItem.AUTHORISATIONS: (
        "Authorisations to act for the business and sending domain checked"
    ),
    ChecklistItem.BRANDING_AUTHORISATION: (
        "Written authorisation for any third-party name, logo or branding, "
        "or none is used"
    ),
    ChecklistItem.LIST_SOURCE: "Recipient list source checked",
    ChecklistItem.LIST_CONSENT_RECORDS: "List consent records checked",
    ChecklistItem.SAMPLE_EMAIL: "Sample email reviewed",
    ChecklistItem.SUBJECT_LINE: "Subject line reviewed",
    ChecklistItem.LANDING_PAGE: "Landing page reviewed",
    ChecklistItem.SIGNUP_FORM: "Signup form reviewed",
    ChecklistItem.REPLY_MAILBOX_TEST: "Reply mailbox tested",
    ChecklistItem.DECLARATIONS_SIGNED: (
        "Signed declarations received (accuracy and authority to sign)"
    ),
    ChecklistItem.MISMATCH_CORRECTION: (
        "Every mismatch corrected or authorised, or no mismatches found"
    ),
}


@dataclass(frozen=True)
class ChecklistEntry:
    account_id: AccountId
    item: ChecklistItem
    evidence: str
    signed_by: str
    signed_at: datetime


@dataclass(frozen=True)
class VerificationChecklist:
    entries: tuple[ChecklistEntry, ...] = ()

    @property
    def signed_items(self) -> frozenset[ChecklistItem]:
        return frozenset(entry.item for entry in self.entries)

    @property
    def missing(self) -> tuple[ChecklistItem, ...]:
        return tuple(item for item in ChecklistItem if item not in self.signed_items)

    @property
    def complete(self) -> bool:
        return not self.missing

    def entry_for(self, item: ChecklistItem) -> ChecklistEntry | None:
        return next((entry for entry in self.entries if entry.item is item), None)


@dataclass(frozen=True)
class ActivationNotice:
    account_id: AccountId
    reference: str
    issued_by: str
    issued_at: datetime


NOT_APPROVED_STATUSES = frozenset(
    {
        AccountStatus.REJECTED,
        AccountStatus.PERMANENTLY_BANNED,
        AccountStatus.SUSPENDED,
    }
)
INCOMPLETE_STATUSES = frozenset(
    {AccountStatus.PENDING_EMAIL, AccountStatus.VERIFICATION_PENDING}
)


def activation_status_for(
    status: AccountStatus, submission_complete: bool
) -> ActivationStatus:
    if status is AccountStatus.APPROVED:
        return ActivationStatus.APPROVED
    if status in NOT_APPROVED_STATUSES:
        return ActivationStatus.NOT_APPROVED
    if status in INCOMPLETE_STATUSES or not submission_complete:
        return ActivationStatus.INCOMPLETE
    return ActivationStatus.PENDING
