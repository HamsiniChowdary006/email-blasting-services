import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from mailer.domain.errors import Err, Ok, Result
from service.application import activation
from service.application.accounts import audit, failure, must_get
from service.application.document_quota import document_quota_failure
from service.application.identity import (
    current_identity_session,
    required_document_kinds,
)
from service.application.types import (
    AdminAccountRow,
    AdminOverview,
    Failure,
    FailureKind,
    ReviewQueueItem,
    ServiceDeps,
)
from service.domain.records import (
    Account,
    AccountId,
    AccountStatus,
    AuditRecord,
    DocumentId,
    DocumentKind,
    DocumentMeta,
)

ALLOWED_CONTENT_TYPES = frozenset(
    {"application/pdf", "image/png", "image/jpeg", "text/plain"}
)
MIN_DOCUMENT_BYTES = 64
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
PDF_SIGNATURE = b"%PDF-"


@dataclass(frozen=True)
class DocumentView:
    meta: DocumentMeta
    content: bytes
    sniffed_content_type: str | None


def sniff_content_type(content: bytes) -> str | None:
    if content.startswith(PDF_SIGNATURE):
        return "application/pdf"
    if content.startswith(PNG_SIGNATURE):
        return "image/png"
    if content.startswith(JPEG_SIGNATURE):
        return "image/jpeg"
    if is_plain_text(content):
        return "text/plain"
    return None


def is_plain_text(content: bytes) -> bool:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if text.lstrip().startswith("<"):
        return False
    return all(character in "\n\r\t" or character.isprintable() for character in text)


@dataclass(frozen=True)
class DocumentUpload:
    kind: DocumentKind
    filename: str
    content_type: str
    content: bytes


def upload_document(
    deps: ServiceDeps, account: Account, upload: DocumentUpload
) -> Result[DocumentMeta, Failure]:
    invalid = validate_upload(deps, account, upload)
    if invalid is not None:
        return invalid
    now = deps.clock.now()
    storage_key = deps.document_store.put(account.id, upload.kind, upload.content)
    meta = DocumentMeta(
        DocumentId(0),
        account.id,
        upload.kind,
        safe_filename(upload.filename),
        upload.content_type,
        len(upload.content),
        hashlib.sha256(upload.content).hexdigest(),
        now,
    )
    document_id = deps.documents.add(meta, storage_key)
    stored = DocumentMeta(
        document_id,
        meta.account_id,
        meta.kind,
        meta.filename,
        meta.content_type,
        meta.size_bytes,
        meta.sha256,
        meta.uploaded_at,
    )
    audit(
        deps,
        account,
        "account",
        "document_uploaded",
        f"kind={upload.kind.value} sha256={meta.sha256[:12]}",
    )
    return Ok(stored)


def validate_upload(
    deps: ServiceDeps, account: Account, upload: DocumentUpload
) -> Err[Failure] | None:
    if account.status not in (
        AccountStatus.PENDING_REVIEW,
        AccountStatus.VERIFICATION_PENDING,
        AccountStatus.HUMAN_REVIEW,
    ):
        return failure(
            FailureKind.FORBIDDEN,
            "not_in_review",
            "Documents are accepted only during verification.",
        )
    if upload.content_type not in ALLOWED_CONTENT_TYPES:
        return failure(
            FailureKind.VALIDATION, "bad_content_type", "Unsupported file type."
        )
    if (
        len(upload.content) < MIN_DOCUMENT_BYTES
        or len(upload.content) > deps.config.max_document_bytes
    ):
        return failure(
            FailureKind.VALIDATION,
            "bad_size",
            "Document must be up to 10 MB.",
        )
    if sniff_content_type(upload.content) != upload.content_type:
        return failure(
            FailureKind.VALIDATION,
            "content_type_mismatch",
            "File contents do not match the declared type.",
        )
    if not upload.filename.strip():
        return failure(FailureKind.VALIDATION, "bad_filename", "Filename required.")
    return document_quota_failure(deps, account, upload.kind, len(upload.content))


def safe_filename(filename: str) -> str:
    cleaned = filename.replace("/", "_").replace("\\", "_").strip()
    return cleaned[:120] or "document"


def review_queue(deps: ServiceDeps) -> tuple[ReviewQueueItem, ...]:
    accounts = deps.accounts.list_by_status(
        AccountStatus.HUMAN_REVIEW
    ) + deps.accounts.list_by_status(AccountStatus.PENDING_REVIEW)
    return tuple(
        ReviewQueueItem(
            account,
            deps.documents.list_for_account(account.id),
            current_identity_session(deps, account.id),
            deps.identity_sessions.list_attempts(account.id),
            activation.activation_state(deps, account),
        )
        for account in accounts
    )


def missing_kinds(deps: ServiceDeps, account: Account) -> frozenset[DocumentKind]:
    present = {doc.kind for doc in deps.documents.list_for_account(account.id)}
    return required_document_kinds(deps, account) - present


def decide_review(
    deps: ServiceDeps, account_id: AccountId, approve: bool, note: str
) -> Result[Account, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status not in (
        AccountStatus.PENDING_REVIEW,
        AccountStatus.HUMAN_REVIEW,
    ):
        return failure(FailureKind.CONFLICT, "not_in_review", "Not awaiting review.")
    blocked = approval_blocked(deps, account, approve)
    if blocked is not None:
        return blocked
    now = deps.clock.now()
    status = decided_status(account, approve)
    reason = f"manual_review:{note.strip()[:200]}"
    deps.accounts.set_status(account.id, status, reason, now)
    if status is AccountStatus.PERMANENTLY_BANNED:
        deps.licenses.revoke_all_for_account(account.id, now)
    updated = must_get(deps, account.id)
    action = "review_approved" if approve else "review_rejected"
    state = activation.activation_state(deps, updated)
    audit(deps, updated, "admin", action, f"{reason} activation={state.status.value}")
    if status is AccountStatus.PERMANENTLY_BANNED:
        audit(deps, updated, "admin", "account_permanently_banned", reason)
    return Ok(updated)


def decided_status(account: Account, approve: bool) -> AccountStatus:
    if approve:
        return AccountStatus.APPROVED
    if account.status is AccountStatus.HUMAN_REVIEW:
        return AccountStatus.PERMANENTLY_BANNED
    return AccountStatus.REJECTED


def approval_blocked(
    deps: ServiceDeps, account: Account, approve: bool
) -> Err[Failure] | None:
    if not approve:
        return None
    if not (account.email_verified and account.domain_verified):
        return failure(
            FailureKind.VALIDATION,
            "verification_incomplete",
            "Email and domain proof must both be verified before approval.",
        )
    if account.status is not AccountStatus.HUMAN_REVIEW:
        missing = missing_kinds(deps, account)
        if missing:
            names = ",".join(sorted(kind.value for kind in missing))
            return failure(
                FailureKind.VALIDATION,
                "documents_incomplete",
                f"Missing documents: {names}",
            )
    return activation.checklist_blocked(deps, account)


def view_document(
    deps: ServiceDeps, account_id: AccountId, document_id: DocumentId
) -> Result[DocumentView, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    meta = next(
        (
            doc
            for doc in deps.documents.list_for_account(account_id)
            if doc.id == document_id
        ),
        None,
    )
    if meta is None:
        return failure(FailureKind.NOT_FOUND, "document_not_found", "No such document.")
    storage_key = deps.documents.storage_key(document_id)
    content = deps.document_store.get(storage_key) if storage_key else None
    if content is None:
        return failure(
            FailureKind.UNAVAILABLE, "document_unavailable", "Document unavailable."
        )
    audit(
        deps,
        account,
        "admin",
        "document_viewed",
        f"kind={meta.kind.value} document_id={int(document_id)}",
    )
    return Ok(DocumentView(meta, content, sniff_content_type(content)))


def suspend_account(
    deps: ServiceDeps, account_id: AccountId, note: str
) -> Result[Account, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status is not AccountStatus.APPROVED:
        return failure(FailureKind.CONFLICT, "not_approved", "Only approved suspend.")
    now = deps.clock.now()
    deps.accounts.set_status(
        account.id, AccountStatus.SUSPENDED, f"suspended:{note.strip()[:200]}", now
    )
    deps.licenses.revoke_all_for_account(account.id, now)
    updated = must_get(deps, account.id)
    audit(deps, updated, "admin", "account_suspended", note.strip()[:200])
    return Ok(updated)


def reinstate_account(
    deps: ServiceDeps, account_id: AccountId
) -> Result[Account, Failure]:
    account = deps.accounts.get(account_id)
    if account is None:
        return failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
    if account.status is not AccountStatus.SUSPENDED:
        return failure(FailureKind.CONFLICT, "not_suspended", "Not suspended.")
    blocked = activation.checklist_blocked(deps, account)
    if blocked is not None:
        return blocked
    now = deps.clock.now()
    deps.accounts.set_status(account.id, AccountStatus.APPROVED, "reinstated", now)
    updated = must_get(deps, account.id)
    audit(deps, updated, "admin", "account_reinstated", "manual")
    return Ok(updated)


def admin_overview(deps: ServiceDeps) -> AdminOverview:
    rows = tuple(admin_row(deps, account) for account in deps.accounts.list_all())
    return AdminOverview(
        rows=rows,
        review_count=count_status(rows, AccountStatus.PENDING_REVIEW)
        + count_status(rows, AccountStatus.HUMAN_REVIEW),
        approved_count=count_status(rows, AccountStatus.APPROVED),
        suspended_count=count_status(rows, AccountStatus.SUSPENDED),
    )


def count_status(rows: tuple[AdminAccountRow, ...], status: AccountStatus) -> int:
    return sum(1 for row in rows if row.account.status is status)


def admin_row(deps: ServiceDeps, account: Account) -> AdminAccountRow:
    missing = tuple(sorted(kind.value for kind in missing_kinds(deps, account)))
    return AdminAccountRow(
        account,
        licence_label(deps, account),
        missing,
        activation.activation_state(deps, account),
    )


def licence_label(deps: ServiceDeps, account: Account) -> str:
    record = deps.licenses.latest_for_account(account.id)
    if account.status is AccountStatus.SUSPENDED:
        label = "Revoked (account suspended)"
    elif account.status is not AccountStatus.APPROVED:
        label = "No licence (not approved)"
    elif not activation.notice_issued(deps, account.id):
        label = "Approved, Activation Notice not issued yet"
    elif record is None:
        label = "Approved, no licence issued yet"
    elif record.revoked_at is not None:
        label = "Licence revoked"
    elif record.expires_at <= deps.clock.now():
        label = "Licence expired, refresh needed"
    else:
        label = f"Licensed until {record.expires_at.isoformat()}"
    return label


def audit_admin(deps: ServiceDeps, action: str, detail: str) -> None:
    deps.audit.append(
        AuditRecord(None, deps.clock.now(), "admin", action, detail[:200])
    )


DECIDED_STATUSES = frozenset(
    {
        AccountStatus.APPROVED,
        AccountStatus.REJECTED,
        AccountStatus.PERMANENTLY_BANNED,
        AccountStatus.SUSPENDED,
    }
)


def purge_expired_documents(deps: ServiceDeps) -> int:
    cutoff = deps.clock.now() - timedelta(
        days=deps.config.identity_document_retention_days
    )
    purged = 0
    for account in deps.accounts.list_all():
        purged += purge_account_documents(deps, account, cutoff)
    return purged


def purge_account_documents(
    deps: ServiceDeps, account: Account, cutoff: datetime
) -> int:
    if account.status not in DECIDED_STATUSES:
        return 0
    documents = deps.documents.list_for_account(account.id)
    if not documents or any(doc.uploaded_at > cutoff for doc in documents):
        return 0
    deleted = deps.documents.delete_for_account(account.id)
    if deleted:
        audit(
            deps,
            account,
            "admin",
            "documents_purged",
            f"count={deleted} retention_days="
            f"{deps.config.identity_document_retention_days}",
        )
    return deleted
