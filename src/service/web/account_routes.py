from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from mailer.domain.errors import Err, Ok, Result
from service.application import accounts as account_cases
from service.application import licensing, review
from service.application.types import (
    Evaluation,
    Failure,
    FailureKind,
    LicenseGrant,
    ServiceDeps,
    SignupGrant,
    SignupRequest,
)
from service.domain.license_token import encode, public_key_bytes
from service.domain.records import (
    REQUIRED_DOCUMENT_KINDS,
    Account,
    AccountId,
    DocumentKind,
    DocumentMeta,
)
from service.web import parsing, serializers

SIGNUP_FIELDS = frozenset(
    {"name", "business_name", "business_email", "sending_domain", "intended_use"}
)
EMAIL_FIELDS = frozenset({"email"})
CODE_FIELDS = frozenset({"code"})
LOGIN_VERIFY_FIELDS = frozenset({"email", "code"})
EMPTY_FIELDS: frozenset[str] = frozenset()
DOCUMENT_FIELDS = frozenset({"kind", "filename", "content_type", "content_base64"})
LICENSE_FIELDS = frozenset({"license_token"})
HTTP_CREATED = 201
LICENSE_VERIFY_IP_LIMIT = 120
LICENSE_PUBLIC_KEY_IP_LIMIT = 60
LICENSE_IP_WINDOW_SECONDS = 3600


def account_router(deps: ServiceDeps) -> APIRouter:
    router = APIRouter()
    for register in REGISTRARS:
        register(router, deps)
    return router


def respond(result: Result[SignupGrant, Failure], status: int = 200) -> JSONResponse:
    if isinstance(result, Err):
        return parsing.failure_response(result.error)
    return JSONResponse(serializers.signup_json(result.value), status_code=status)


def evaluation_response(result: Result[Evaluation, Failure]) -> JSONResponse:
    if isinstance(result, Err):
        return parsing.failure_response(result.error)
    return JSONResponse(serializers.evaluation_json(result.value))


def license_response(result: Result[LicenseGrant, Failure]) -> JSONResponse:
    if isinstance(result, Err):
        return parsing.failure_response(result.error)
    return JSONResponse(serializers.license_json(result.value))


def register_signup(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts", status_code=HTTP_CREATED)
    async def signup(request: Request) -> JSONResponse:
        body = await parsing.json_body(request, SIGNUP_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        result = account_cases.signup(deps, signup_request(body.value, request))
        return respond(result, HTTP_CREATED)


def register_login_request(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/login/request")
    async def login_request(request: Request) -> JSONResponse:
        body = await parsing.json_body(request, EMAIL_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        result = account_cases.request_login_otp(
            deps, parsing.text_field(body.value, "email"), parsing.client_ip(request)
        )
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        response_body: dict[str, object] = {"status": "code_sent_if_account_exists"}
        if result.value is not None:
            response_body["dev_code"] = result.value
        return JSONResponse(response_body)


def register_login_verify(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/login/verify")
    async def login_verify(request: Request) -> JSONResponse:
        body = await parsing.json_body(request, LOGIN_VERIFY_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        result = account_cases.verify_login_otp(
            deps,
            parsing.text_field(body.value, "email"),
            parsing.text_field(body.value, "code"),
            parsing.client_ip(request),
        )
        return respond(result)


def register_verify_email(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/verify-email")
    async def verify_email(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        body = await parsing.json_body(request, CODE_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        result = account_cases.verify_email_otp(
            deps,
            AccountId(account_id),
            parsing.text_field(body.value, "code"),
            parsing.client_ip(request),
        )
        return respond(result)


def signup_request(body: dict[str, object], request: Request) -> SignupRequest:
    return SignupRequest(
        parsing.text_field(body, "name"),
        parsing.text_field(body, "business_name"),
        parsing.text_field(body, "business_email"),
        parsing.text_field(body, "sending_domain"),
        parsing.text_field(body, "intended_use"),
        parsing.client_ip(request),
    )


def register_get_account(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/accounts/{account_id}")
    async def get_account(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        account = authorized(deps, account_id, request)
        if isinstance(account, Err):
            return parsing.failure_response(account.error)
        return JSONResponse(serializers.account_json(account.value))


def register_verify_domain(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/verify-domain")
    async def verify_domain(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, EMPTY_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        return evaluation_response(
            account_cases.verify_domain(deps, ready.value, parsing.client_ip(request))
        )


def register_evaluate(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/evaluate")
    async def evaluate(account_id: parsing.BoundedId, request: Request) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, EMPTY_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        return evaluation_response(
            account_cases.evaluate(deps, ready.value, parsing.client_ip(request))
        )


def register_upload_document(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/documents", status_code=HTTP_CREATED)
    async def upload_document(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, DOCUMENT_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        body = await parsing.json_body(request, DOCUMENT_FIELDS)
        if isinstance(body, Err):
            return parsing.failure_response(body.error)
        return document_response(deps, ready.value, body.value)


def document_response(
    deps: ServiceDeps, account: Account, body: dict[str, object]
) -> JSONResponse:
    upload = parse_upload(body)
    if isinstance(upload, Err):
        return parsing.failure_response(upload.error)
    result: Result[DocumentMeta, Failure] = review.upload_document(
        deps, account, upload.value
    )
    if isinstance(result, Err):
        return parsing.failure_response(result.error)
    return JSONResponse(serializers.document_json(result.value), status_code=201)


def parse_upload(body: dict[str, object]) -> Result[review.DocumentUpload, Failure]:
    try:
        kind = DocumentKind(parsing.text_field(body, "kind"))
    except ValueError:
        return Err(Failure(FailureKind.VALIDATION, "bad_kind", "Unknown kind."))
    if kind not in REQUIRED_DOCUMENT_KINDS:
        return Err(Failure(FailureKind.VALIDATION, "bad_kind", "Unknown kind."))
    content = parsing.decode_base64(parsing.text_field(body, "content_base64"))
    if content is None:
        return Err(Failure(FailureKind.VALIDATION, "bad_base64", "Bad content."))
    upload = review.DocumentUpload(
        kind,
        parsing.text_field(body, "filename"),
        parsing.text_field(body, "content_type"),
        content,
    )
    return Ok(upload)


def register_issue_license(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/license")
    async def issue_license(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, EMPTY_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        return license_response(licensing.issue_for_account(deps, ready.value))


def register_refresh_license(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/license/refresh")
    async def refresh_license(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, LICENSE_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        token = await license_token_from(request)
        if isinstance(token, Err):
            return parsing.failure_response(token.error)
        return license_response(
            licensing.refresh_license(deps, ready.value, token.value)
        )


def register_revoke_license(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/accounts/{account_id}/license/revoke")
    async def revoke_license(
        account_id: parsing.BoundedId, request: Request
    ) -> JSONResponse:
        ready = await authorized_body(deps, account_id, request, LICENSE_FIELDS)
        if isinstance(ready, Err):
            return parsing.failure_response(ready.error)
        token = await license_token_from(request)
        if isinstance(token, Err):
            return parsing.failure_response(token.error)
        result = licensing.revoke_license(deps, ready.value, token.value)
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        return JSONResponse({"status": "revoked"})


def register_public_key(router: APIRouter, deps: ServiceDeps) -> None:
    @router.get("/license/public-key")
    async def public_key(request: Request) -> JSONResponse:
        if not deps.rate_limiter.allow(
            f"license-public-key:{parsing.client_ip(request)}",
            LICENSE_PUBLIC_KEY_IP_LIMIT,
            LICENSE_IP_WINDOW_SECONDS,
        ):
            return parsing.failure_response(
                Failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many requests.")
            )
        key = encode(public_key_bytes(deps.config.app_secret))
        return JSONResponse({"algorithm": "EdDSA", "public_key": key})


def register_verify_license(router: APIRouter, deps: ServiceDeps) -> None:
    @router.post("/license/verify")
    async def verify_license(request: Request) -> JSONResponse:
        if not deps.rate_limiter.allow(
            f"license-verify:{parsing.client_ip(request)}",
            LICENSE_VERIFY_IP_LIMIT,
            LICENSE_IP_WINDOW_SECONDS,
        ):
            return parsing.failure_response(
                Failure(FailureKind.RATE_LIMITED, "rate_limited", "Too many requests.")
            )
        token = await license_token_from(request)
        if isinstance(token, Err):
            return parsing.failure_response(token.error)
        result = licensing.verify_for_desktop(deps, token.value)
        if isinstance(result, Err):
            return parsing.failure_response(result.error)
        claims = result.value
        return JSONResponse(
            {
                "valid": True,
                "account_id": int(claims.account_id),
                "sending_domain": claims.sending_domain,
                "expires_at": claims.expires_at.isoformat(),
            }
        )


async def license_token_from(request: Request) -> Result[str, Failure]:
    body = await parsing.json_body(request, LICENSE_FIELDS)
    if isinstance(body, Err):
        return body
    return Ok(parsing.text_field(body.value, "license_token"))


def authorized(
    deps: ServiceDeps, account_id: int, request: Request
) -> Result[Account, Failure]:
    return account_cases.authenticate_account(
        deps, AccountId(account_id), parsing.bearer_token(request)
    )


async def authorized_body(
    deps: ServiceDeps,
    account_id: int,
    request: Request,
    allowed: frozenset[str],
) -> Result[Account, Failure]:
    body = await parsing.json_body(request, allowed)
    if isinstance(body, Err):
        return body
    return authorized(deps, account_id, request)


Registrar = Callable[[APIRouter, ServiceDeps], None]
REGISTRARS: tuple[Registrar, ...] = (
    register_signup,
    register_login_request,
    register_login_verify,
    register_verify_email,
    register_get_account,
    register_verify_domain,
    register_evaluate,
    register_upload_document,
    register_issue_license,
    register_refresh_license,
    register_revoke_license,
    register_verify_license,
    register_public_key,
)
