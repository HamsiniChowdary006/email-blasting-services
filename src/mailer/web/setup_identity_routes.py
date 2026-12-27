from collections.abc import Awaitable
from typing import TYPE_CHECKING, Callable

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from mailer.application.account_identity import GENERIC_IDENTITY_REFUSALS
from mailer.domain.account import GateKind, GateState
from mailer.domain.errors import Err
from mailer.web import messages_setup as setup_messages

if TYPE_CHECKING:
    from mailer.web.app import AppDeps
    from mailer.web.setup_routes import SetupPage

RenderSetup = Callable[["AppDeps", Request, "SetupPage"], HTMLResponse]
GrantSession = Callable[["AppDeps", Response], None]


def verification_signature(deps: "AppDeps", state: GateState) -> str:
    snapshot = deps.account_gate.snapshot()
    identity = snapshot.identity_check_available if snapshot is not None else False
    documents = snapshot.documents_required if snapshot is not None else False
    profile = state.profile
    domain = profile.domain_verified if profile is not None else False
    return f"{state.kind.value}:{int(identity)}:{int(documents)}:{int(domain)}"


def show_verification_poll(state: GateState) -> bool:
    if state.kind is GateKind.PENDING_REVIEW:
        return True
    profile = state.profile
    return (
        state.kind is GateKind.PENDING_EMAIL
        and profile is not None
        and profile.email_verified
        and not profile.domain_verified
    )


def make_identity_submit(
    deps: "AppDeps", render_setup: RenderSetup, page_type: type["SetupPage"]
) -> Callable[[Request], Awaitable[Response]]:
    async def identity_submit(request: Request) -> Response:
        await request.form()
        result = deps.account_gate.start_identity_check()
        if isinstance(result, Err):
            if result.error.code in GENERIC_IDENTITY_REFUSALS:
                return render_setup(deps, request, page_type())
            page = page_type(
                error=setup_messages.error_text(result.error.code, result.error.message)
            )
            return render_setup(deps, request, page)
        page = page_type(identity_start_url=result.value.start_url)
        return render_setup(deps, request, page)

    return identity_submit


def make_verification_status_submit(
    deps: "AppDeps", grant_session: GrantSession
) -> Callable[[Request], Awaitable[Response]]:
    async def verification_status_submit(request: Request) -> Response:
        await request.form()
        result = deps.account_gate.check_verification()
        state = (
            result.value if not isinstance(result, Err) else deps.account_gate.state()
        )
        response = JSONResponse(
            {
                "state": state.kind.value,
                "signature": verification_signature(deps, state),
            }
        )
        grant_session(deps, response)
        return response

    return verification_status_submit


def show_identity(deps: "AppDeps", state: GateState, page: "SetupPage") -> bool:
    snapshot = deps.account_gate.snapshot()
    return (
        state.kind is GateKind.PENDING_REVIEW
        and snapshot is not None
        and snapshot.identity_check_available
        and not page.identity_start_url
    )


def show_documents(deps: "AppDeps", state: GateState) -> bool:
    snapshot = deps.account_gate.snapshot()
    return (
        state.kind is GateKind.PENDING_REVIEW
        and snapshot is not None
        and snapshot.documents_required
        and not snapshot.identity_check_available
    )


def show_verification_wait(
    deps: "AppDeps", state: GateState, page: "SetupPage"
) -> bool:
    return (
        state.kind is GateKind.PENDING_REVIEW
        and not show_identity(deps, state, page)
        and not show_documents(deps, state)
        and not page.identity_start_url
    )
