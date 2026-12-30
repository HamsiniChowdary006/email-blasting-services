from mailer.domain.errors import Err
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.records import Account, DocumentKind


def document_quota_failure(
    deps: ServiceDeps, account: Account, kind: DocumentKind, size_bytes: int
) -> Err[Failure] | None:
    existing = deps.documents.list_for_account(account.id)
    same_kind = [doc for doc in existing if doc.kind is kind]
    total_bytes = sum(doc.size_bytes for doc in existing) + size_bytes
    if (
        len(same_kind) >= deps.config.max_documents_per_kind
        or total_bytes > deps.config.max_document_total_bytes
    ):
        return Err(
            Failure(
                FailureKind.VALIDATION,
                "document_quota_exceeded",
                "Document limit reached for this account.",
            )
        )
    return None
