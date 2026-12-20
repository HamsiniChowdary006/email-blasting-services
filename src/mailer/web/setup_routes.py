from collections.abc import Awaitable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Mapping

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import UploadFile

from mailer.application.auth import grant_account_session, verify_csrf
from mailer.application.campaigns import current_draft
from mailer.domain.account import (
    REQUIRED_DOCUMENTS,
    DocumentUpload,
    GateKind,
    GateState,
    SignupDetails,
)
from mailer.domain.errors import Err, Ok
from mailer.domain.values import email_address
from mailer.web import messages
from mailer.web import messages_setup as setup_messages
from mailer.web.auth_routes import (
    CSRF_COOKIE,
    HTTP_FORBIDDEN,
    HTTP_OK,
    clear_session_cookie,
    set_csrf_cookie,
    set_session_cookie,
)
from mailer.web.page_context import redirect
from mailer.web.rendering import business_name, render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

MAX_DOCUMENT_BYTES = 3_500_000
DOCUMENT_KINDS = frozenset(kind for kind, _label in REQUIRED_DOCUMENTS)


@dataclass(frozen=True)
class SetupPage:
    error: str = ""
    notice: str = ""
    show_code: bool = False


def setup_context(
    deps: "AppDeps", page: SetupPage, csrf_token: str
) -> dict[str, object]:
    gate = deps.account_gate
    state = gate.state()
    snapshot = gate.snapshot()
    profile = state.profile
    proof = snapshot.proof if snapshot is not None else None
    return {
        "signed_in": state.kind is GateKind.ACTIVE,
        "current_page": "account",
        "step_two_enabled": current_draft(deps.campaigns) is not None,
        "company_name": business_name(deps.user_config),
        "csrf_token": csrf_token,
        "title": setup_messages.SETUP_TITLE,
        "heading": setup_messages.SETUP_HEADING,
        "intro": setup_messages.SETUP_INTRO,
        "state_heading": setup_messages.gate_heading(state),
        "state_body": setup_messages.gate_body(state),
        "error": page.error,
        "notice": page.notice,
        "enabled": gate.enabled,
        "show_signup": state.kind is GateKind.NOT_SIGNED_IN,
        "show_login": show_login(state),
        "show_code": show_code(deps, state, page),
        "show_domain_proof": show_domain_proof(state),
        "show_documents": state.kind is GateKind.PENDING_REVIEW,
        "show_check": profile is not None,
        "show_continue": profile is not None,
        "account_id": profile.account_id if profile is not None else 0,
        "account_id_text": setup_messages.ACCOUNT_ID_TEXT,
        "business_email": profile.business_email if profile is not None else "",
        "sending_domain": profile.sending_domain if profile is not None else "",
        "txt_name": proof.txt_name if proof is not None else "",
        "txt_value": proof.txt_value if proof is not None else "",
        "documents": [
            {"kind": kind, "label": label} for kind, label in REQUIRED_DOCUMENTS
        ],
        "labels": labels(),
    }


def labels() -> dict[str, str]:
    return {
        "signup_heading": setup_messages.SIGNUP_HEADING,
        "login_heading": setup_messages.LOGIN_HEADING,
        "name": setup_messages.NAME_LABEL,
        "business_name": setup_messages.BUSINESS_NAME_LABEL,
        "business_email": setup_messages.BUSINESS_EMAIL_LABEL,
        "sending_domain": setup_messages.SENDING_DOMAIN_LABEL,
        "sending_domain_help": setup_messages.SENDING_DOMAIN_HELP,
        "intended_use": setup_messages.INTENDED_USE_LABEL,
        "create_account": setup_messages.CREATE_ACCOUNT_BUTTON,
        "send_login_code": setup_messages.SEND_LOGIN_CODE_BUTTON,
        "code_heading": setup_messages.CODE_HEADING,
        "code": setup_messages.CODE_LABEL,
        "verify": setup_messages.VERIFY_BUTTON,
        "check": setup_messages.CHECK_BUTTON,
        "continue_app": setup_messages.CONTINUE_BUTTON,
        "settings": setup_messages.SETTINGS_BUTTON,
        "sign_out_account": setup_messages.SIGN_OUT_ACCOUNT_BUTTON,
        "documents_heading": setup_messages.DOCUMENTS_HEADING,
        "documents_intro": setup_messages.DOCUMENTS_INTRO,
        "document_kind": setup_messages.DOCUMENT_KIND_LABEL,
        "document_file": setup_messages.DOCUMENT_FILE_LABEL,
        "upload_document": setup_messages.UPLOAD_DOCUMENT_BUTTON,
        "domain_proof_heading": setup_messages.DOMAIN_PROOF_HEADING,
        "domain_proof_intro": setup_messages.DOMAIN_PROOF_INTRO,
        "txt_name": setup_messages.TXT_NAME_LABEL,
        "txt_value": setup_messages.TXT_VALUE_LABEL,
    }


def show_login(state: GateState) -> bool:
    return state.kind in (
        GateKind.NOT_SIGNED_IN,
        GateKind.EXPIRED,
        GateKind.REVOKED,
        GateKind.INVALID,
        GateKind.SUSPENDED,
    )


def show_code(deps: "AppDeps", state: GateState, page: SetupPage) -> bool:
    if page.show_code:
        return True
    profile = state.profile
    if profile is not None and not profile.email_verified:
        return True
    snapshot = deps.account_gate.snapshot()
    return profile is None and snapshot is not None and bool(snapshot.pending_email)


def show_domain_proof(state: GateState) -> bool:
    profile = state.profile
    return (
        profile is not None
        and profile.email_verified
        and not profile.domain_verified
        and state.kind in (GateKind.PENDING_EMAIL, GateKind.PENDING_REVIEW)
    )


def render_setup(deps: "AppDeps", request: Request, page: SetupPage) -> HTMLResponse:
    from mailer.application.auth import make_csrf_token, new_csrf_cookie_value

    basis = request.cookies.get(CSRF_COOKIE, "")
    fresh_value: str | None = None
    if not basis:
        fresh_value = new_csrf_cookie_value(deps.auth)
        basis = fresh_value
    token = make_csrf_token(deps.auth, basis)
    response = render_page("setup.html", HTTP_OK, setup_context(deps, page, token))
    if fresh_value is not None:
        set_csrf_cookie(response, fresh_value, deps)
    return response


def grant_local_session(deps: "AppDeps", response: Response) -> None:
    profile = deps.account_gate.profile()
    if profile is None:
        return
    parsed = email_address(profile.business_email)
    if isinstance(parsed, Err):
        return
    grant = grant_account_session(deps.auth, parsed.value)
    set_session_cookie(response, grant.raw_session_id, deps)


def form_text(form: Mapping[str, object], name: str) -> str:
    value = form.get(name, "")
    return value.strip() if isinstance(value, str) else ""


def make_setup_page(
    deps: "AppDeps",
) -> Callable[[Request], HTMLResponse]:
    def setup_page(request: Request) -> HTMLResponse:
        return render_setup(deps, request, SetupPage())

    return setup_page


def make_signup_submit(
    deps: "AppDeps",
) -> Callable[[Request], Awaitable[Response]]:
    async def signup_submit(request: Request) -> Response:
        form = dict(await request.form())
        details = SignupDetails(
            form_text(form, "name"),
            form_text(form, "business_name"),
            form_text(form, "business_email"),
            form_text(form, "sending_domain").lower(),
            form_text(form, "intended_use"),
        )
        if not all(
            (
                details.name,
                details.business_name,
                details.business_email,
                details.sending_domain,
                details.intended_use,
            )
        ):
            page = SetupPage(error="Fill in every field to create your account.")
            return render_setup(deps, request, page)
        result = deps.account_gate.signup(details)
        if isinstance(result, Err):
            page = SetupPage(
                error=setup_messages.error_text(result.error.code, result.error.message)
            )
            return render_setup(deps, request, page)
        return render_setup(
            deps, request, SetupPage(notice=setup_messages.CODE_SENT, show_code=True)
        )

    return signup_submit


def make_login_submit(
    deps: "AppDeps",
) -> Callable[[Request], Awaitable[Response]]:
    async def login_submit(request: Request) -> Response:
        form = dict(await request.form())
        result = deps.account_gate.request_login_code(form_text(form, "business_email"))
        if isinstance(result, Err):
            page = SetupPage(
                error=setup_messages.error_text(result.error.code, result.error.message)
            )
            return render_setup(deps, request, page)
        return render_setup(
            deps, request, SetupPage(notice=setup_messages.CODE_SENT, show_code=True)
        )

    return login_submit


def make_verify_submit(
    deps: "AppDeps",
) -> Callable[[Request], Awaitable[Response]]:
    async def verify_submit(request: Request) -> Response:
        form = dict(await request.form())
        result = deps.account_gate.verify_code(form_text(form, "code"))
        if isinstance(result, Err):
            page = SetupPage(
                error=setup_messages.error_text(
                    result.error.code, result.error.message
                ),
                show_code=True,
            )
            return render_setup(deps, request, page)
        response = render_setup(deps, request, SetupPage())
        grant_local_session(deps, response)
        return response

    return verify_submit


def make_check_submit(
    deps: "AppDeps",
) -> Callable[[Request], Awaitable[Response]]:
    async def check_submit(request: Request) -> Response:
        result = deps.account_gate.check_verification()
        if isinstance(result, Err):
            page = SetupPage(
                error=setup_messages.error_text(result.error.code, result.error.message)
            )
            return render_setup(deps, request, page)
        response = render_setup(deps, request, SetupPage())
        grant_local_session(deps, response)
        return response

    return check_submit


def make_document_submit(
    deps: "AppDeps",
) -> Callable[[Request], Awaitable[Response]]:
    async def document_submit(request: Request) -> Response:
        form = dict(await request.form())
        upload = await document_upload(form)
        if isinstance(upload, Err):
            return render_setup(deps, request, SetupPage(error=upload.error))
        result = deps.account_gate.upload_document(upload.value)
        if isinstance(result, Err):
            page = SetupPage(
                error=setup_messages.error_text(result.error.code, result.error.message)
            )
            return render_setup(deps, request, page)
        return render_setup(
            deps, request, SetupPage(notice=setup_messages.DOCUMENT_UPLOADED)
        )

    return document_submit


async def document_upload(
    form: Mapping[str, object],
) -> Ok[DocumentUpload] | Err[str]:
    kind = form_text(form, "kind")
    document = form.get("document")
    if kind not in DOCUMENT_KINDS or not isinstance(document, UploadFile):
        return Err("Choose a document type and a file to upload.")
    content = await document.read()
    if not content:
        return Err("That file was empty. Choose the document file again.")
    if len(content) > MAX_DOCUMENT_BYTES:
        return Err("That file is too large. Upload a file under 3.5 MB.")
    return Ok(
        DocumentUpload(
            kind,
            document.filename or "document",
            document.content_type or "application/octet-stream",
            content,
        )
    )


def make_continue_submit(
    deps: "AppDeps",
) -> Callable[[Request], Response]:
    def continue_submit(request: Request) -> Response:
        target = "/settings" if deps.user_config.current() is None else "/"
        response: RedirectResponse = redirect(target)
        grant_local_session(deps, response)
        return response

    return continue_submit


def make_sign_out_submit(
    deps: "AppDeps",
) -> Callable[[Request], Response]:
    def sign_out_submit(request: Request) -> Response:
        deps.account_gate.sign_out_account()
        response = render_setup(deps, request, SetupPage())
        clear_session_cookie(response, deps)
        return response

    return sign_out_submit


def make_require_setup_csrf(deps: "AppDeps") -> Callable[..., None]:
    def require_csrf(request: Request, csrf_token: str = Form("")) -> None:
        basis = request.cookies.get(CSRF_COOKIE, "")
        if not verify_csrf(deps.auth, basis, csrf_token):
            raise HTTPException(status_code=HTTP_FORBIDDEN, detail=messages.CSRF_ERROR)

    return require_csrf


def create_setup_router(deps: "AppDeps") -> APIRouter:
    require_csrf = make_require_setup_csrf(deps)
    router = APIRouter()
    router.add_api_route(
        "/setup", make_setup_page(deps), methods=["GET"], response_class=HTMLResponse
    )
    for path, handler in (
        ("/setup/signup", make_signup_submit(deps)),
        ("/setup/login", make_login_submit(deps)),
        ("/setup/verify", make_verify_submit(deps)),
        ("/setup/check", make_check_submit(deps)),
        ("/setup/document", make_document_submit(deps)),
        ("/setup/continue", make_continue_submit(deps)),
        ("/setup/sign-out", make_sign_out_submit(deps)),
    ):
        router.add_api_route(
            path,
            handler,
            methods=["POST"],
            dependencies=[Depends(require_csrf)],
        )
    return router
