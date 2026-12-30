import hashlib
import hmac
from datetime import timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from mailer.domain.errors import Err, Result
from service.application import activation, review
from service.application.types import Failure, FailureKind, ServiceDeps
from service.domain.activation import ChecklistItem
from service.domain.records import AccountId, DocumentId, encode_token, token_hash
from service.web import parsing, serializers

ADMIN_COOKIE = "service_admin"
ADMIN_SESSION_HOURS = 8
LOGIN_FIELDS = frozenset({"admin_token"})
REVIEW_FIELDS = frozenset({"decision", "note"})
NOTE_FIELDS = frozenset({"note"})
EMPTY_FIELDS: frozenset[str] = frozenset()
CHECKLIST_FIELDS = frozenset({"evidence"})
NOTICE_FIELDS = frozenset({"reference"})
COOKIE_PARTS = 3


def admin_router(deps: ServiceDeps) -> APIRouter:
    router = APIRouter()
    register_login(router, deps)
    register_queue(router, deps)
    register_document_view(router, deps)
    register_decisions(router, deps)
    register_activation(router, deps)
    register_purge(router, deps)
    return router


def register_purge(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/documents/purge")
    async def purge_documents(request: Request) -> JSONResponse:
        ready = await admin_body(deps, request, EMPTY_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        return JSONResponse({"purged": review.purge_expired_documents(deps)})


def register_login(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/login")
    async def admin_login(request: Request) -> JSONResponse:
        body = await parsing.json_body(request, LOGIN_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        if not admin_enabled(deps):
            return parsing.failure_response(disabled_failure())
        if not deps.rate_limiter.allow(
            f"admin-login:{parsing.client_ip(request)}", 10, 900
        ):
            return parsing.failure_response(
                Failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many attempts.")
            )
        supplied = parsing.text_field(body.value, "admin_token")
        if not hmac.compare_digest(token_hash(supplied), deps.config.admin_token_hash):
            return parsing.failure_response(
                Failure(FailureKind.UNAUTHORIZED, "bad_admin_token", "Bad token.")
            )
        cookie = make_admin_cookie(deps)
        response = JSONResponse({"csrf_token": csrf_token(deps, cookie)})
        response.set_cookie(
            ADMIN_COOKIE,
            cookie,
            httponly=True,
            secure=deps.config.cookie_secure,
            samesite="strict",
        )
        return response


def register_queue(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/admin/review-queue")
    async def review_queue(request: Request) -> JSONResponse:
        denied = require_admin(deps, request, csrf=False)
        if denied is not None:
            return denied
        items = [
            {
                **serializers.admin_account_json(item.account, item.activation),
                "documents": [serializers.document_json(doc) for doc in item.documents],
                "identity_check": serializers.identity_json(item.identity),
                "identity_attempts": [
                    serializers.attempt_json(attempt) for attempt in item.attempts
                ],
                "missing_kinds": sorted(
                    kind.value for kind in review.missing_kinds(deps, item.account)
                ),
            }
            for item in review.review_queue(deps)
        ]
        return JSONResponse({"queue": items})

    @router.get("/admin/accounts/{account_id}/documents")
    async def account_documents(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        denied = require_admin(deps, request, csrf=False)
        if denied is not None:
            return denied
        documents = deps.documents.list_for_account(AccountId(account_id))
        return JSONResponse(
            {"documents": [serializers.document_json(doc) for doc in documents]}
        )

    @router.get("/admin/accounts/{account_id}/audit")
    async def account_audit(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        denied = require_admin(deps, request, csrf=False)
        if denied is not None:
            return denied
        events = deps.audit.list_for_account(AccountId(account_id))
        return JSONResponse(
            {"audit": [serializers.audit_json(event) for event in events]}
        )


def register_document_view(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/admin/accounts/{account_id}/documents/{document_id}")
    async def view_document(
        account_id: parsing.BoundedId, document_id: parsing.BoundedId, request: Request
    ) -> Response:
        denied = require_admin(deps, request, csrf=False)
        if denied is not None:
            return denied
        result = review.view_document(
            deps, AccountId(account_id), DocumentId(document_id)
        )
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return document_response(result.value)


def register_decisions(router: APIRouter, deps: ServiceDeps) -> None:
    register_review(router, deps)
    register_suspend(router, deps)
    register_reinstate(router, deps)


def register_review(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/accounts/{account_id}/review")
    async def decide(account_id: parsing.BoundedId, request: Request) -> JSONResponse:
        ready = await admin_body(deps, request, REVIEW_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        decision = parsing.text_field(ready.value, "decision")
        if decision not in ("approve", "reject"):
            return parsing.failure_response(
                Failure(FailureKind.VALIDATION, "bad_decision", "Bad decision.")
            )
        result = review.decide_review(
            deps,
            AccountId(account_id),
            decision == "approve",
            parsing.text_field(ready.value, "note"),
        )
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse(
            serializers.admin_account_json(
                result.value, activation.activation_state(deps, result.value)
            )
        )


def register_suspend(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/accounts/{account_id}/suspend")
    async def suspend(account_id: parsing.BoundedId, request: Request) -> JSONResponse:
        ready = await admin_body(deps, request, NOTE_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        result = review.suspend_account(
            deps, AccountId(account_id), parsing.text_field(ready.value, "note")
        )
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse(
            serializers.admin_account_json(
                result.value, activation.activation_state(deps, result.value)
            )
        )


def register_reinstate(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/accounts/{account_id}/reinstate")
    async def reinstate(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await admin_body(deps, request, EMPTY_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        result = review.reinstate_account(deps, AccountId(account_id))
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse(
            serializers.admin_account_json(
                result.value, activation.activation_state(deps, result.value)
            )
        )


async def admin_body(
    deps: ServiceDeps, request: Request, allowed: frozenset[str]
) -> Result[dict[str, object], Failure]:
    failure = admin_failure(deps, request, csrf=True)
    if failure is not None:
        return Err(failure)
    return await parsing.json_body(request, allowed)


def require_admin(
    deps: ServiceDeps, request: Request, csrf: bool
) -> JSONResponse | None:
    failure = admin_failure(deps, request, csrf)
    return parsing.failure_response(failure) if failure is not None else None


def admin_enabled(deps: ServiceDeps) -> bool:
    return bool(deps.config.admin_token_hash.strip())


def disabled_failure() -> Failure:
    return Failure(FailureKind.UNAVAILABLE, "admin_disabled", "Admin is disabled.")


def is_admin(deps: ServiceDeps, request: Request) -> bool:
    return admin_failure(deps, request, csrf=False) is None


def admin_failure(deps: ServiceDeps, request: Request, csrf: bool) -> Failure | None:
    if not admin_enabled(deps):
        return disabled_failure()
    cookie = request.cookies.get(ADMIN_COOKIE, "")
    if not valid_admin_cookie(deps, cookie):
        return Failure(FailureKind.UNAUTHORIZED, "admin_required", "Login first.")
    if csrf and not hmac.compare_digest(
        csrf_token(deps, cookie), request.headers.get("x-csrf-token", "")
    ):
        return Failure(FailureKind.FORBIDDEN, "csrf_failed", "CSRF check failed.")
    return None


def make_admin_cookie(deps: ServiceDeps) -> str:
    expires = deps.clock.now() + timedelta(hours=ADMIN_SESSION_HOURS)
    nonce = encode_token(deps.secrets.token_bytes(16))
    payload = f"{int(expires.timestamp())}.{nonce}"
    return f"{payload}.{admin_signature(deps, payload)}"


def valid_admin_cookie(deps: ServiceDeps, cookie: str) -> bool:
    parts = cookie.split(".")
    if len(parts) != COOKIE_PARTS:
        return False
    payload = f"{parts[0]}.{parts[1]}"
    if not hmac.compare_digest(admin_signature(deps, payload), parts[2]):
        return False
    try:
        expires = int(parts[0])
    except ValueError:
        return False
    return int(deps.clock.now().timestamp()) < expires


def csrf_token(deps: ServiceDeps, cookie: str) -> str:
    key = hashlib.sha256(b"account-service:csrf:" + deps.config.app_secret).digest()
    return hmac.new(key, cookie.encode(), hashlib.sha256).hexdigest()


def admin_signature(deps: ServiceDeps, payload: str) -> str:
    material = (
        b"account-service:admin:"
        + deps.config.app_secret
        + b":"
        + deps.config.admin_token_hash.encode()
    )
    key = hashlib.sha256(material).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def document_response(view: review.DocumentView) -> Response:
    sniffed = view.sniffed_content_type
    trusted = sniffed is not None and sniffed == view.meta.content_type
    media_type = sniffed if trusted else "application/octet-stream"
    disposition = "inline" if trusted else "attachment"
    filename = review.safe_filename(view.meta.filename).replace('"', "_")
    return Response(
        content=view.content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "no-store",
        },
    )


def register_activation(router: APIRouter, deps: ServiceDeps) -> None:
    register_activation_read(router, deps)
    register_checklist(router, deps)
    register_notice(router, deps)


def register_activation_read(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/admin/accounts/{account_id}/activation")
    async def read_activation(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        denied = require_admin(deps, request, csrf=False)
        if denied is not None:
            return denied
        account = deps.accounts.get(AccountId(account_id))
        if account is None:
            return parsing.failure_response(
                Failure(FailureKind.NOT_FOUND, "account_not_found", "No such account.")
            )
        state = activation.activation_state(deps, account)
        return JSONResponse(
            {
                **serializers.admin_account_json(account, state),
                **serializers.activation_json(state),
            }
        )


def register_checklist(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/accounts/{account_id}/checklist")
    async def sign_off(account_id: parsing.BoundedId, request: Request) -> JSONResponse:
        ready = await admin_body(deps, request, CHECKLIST_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        sign_offs = parsed_sign_offs(ready.value.get("evidence"))
        if sign_offs is None:
            return parsing.failure_response(
                Failure(
                    FailureKind.VALIDATION,
                    "checklist_evidence_required",
                    "Evidence must map checklist items to evidence text.",
                )
            )
        result = activation.sign_off_checklist(deps, AccountId(account_id), sign_offs)
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        account = deps.accounts.get(AccountId(account_id))
        state = activation.activation_state(deps, account) if account else None
        return JSONResponse(
            serializers.activation_json(state) if state is not None else {}
        )


def parsed_sign_offs(
    raw: object,
) -> tuple[tuple[ChecklistItem, str], ...] | None:
    if not isinstance(raw, dict) or not raw:
        return None
    sign_offs: list[tuple[ChecklistItem, str]] = []
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return None
        try:
            item = ChecklistItem(key)
        except ValueError:
            return None
        sign_offs.append((item, value))
    return tuple(sign_offs)


def register_notice(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/admin/accounts/{account_id}/activation-notice")
    async def issue_notice(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await admin_body(deps, request, NOTICE_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        result = activation.issue_activation_notice(
            deps,
            AccountId(account_id),
            parsing.text_field(ready.value, "reference"),
        )
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        account = deps.accounts.get(AccountId(account_id))
        state = activation.activation_state(deps, account) if account else None
        return JSONResponse(
            serializers.activation_json(state) if state is not None else {}
        )
