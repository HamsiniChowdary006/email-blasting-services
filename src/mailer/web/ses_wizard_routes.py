from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from mailer.application.auth import SessionUser
from mailer.application.ses_wizard import SesWizardView
from mailer.domain.errors import Ok, Result
from mailer.domain.ses_setup import SES_REGIONS, SimulatorKind, WizardStep
from mailer.domain.user_config import ConfigFieldError
from mailer.web import messages
from mailer.web import messages_ses_wizard as copy
from mailer.web.auth_routes import HTTP_OK, make_require_client, make_require_csrf
from mailer.web.page_context import client_context, redirect
from mailer.web.rendering import render_page

if TYPE_CHECKING:
    from mailer.web.app import AppDeps

HTTP_NOT_FOUND = 404


def step_rows(view: SesWizardView, current: int) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for assessment in view.assessments:
        headline, fix = copy.step_copy(assessment.detail)
        rows.append(
            {
                "number": assessment.step.value,
                "title": copy.STEP_TITLES[assessment.step.value],
                "state": assessment.state.value,
                "state_label": copy.STATE_LABELS[assessment.state.value],
                "headline": headline,
                "fix": fix,
                "is_current": assessment.step.value == current,
            }
        )
    return rows


def dns_rows(view: SesWizardView) -> list[dict[str, object]]:
    return [
        {
            "kind": record.kind,
            "host": record.host,
            "value": record.value,
            "purpose": copy.DNS_PURPOSES[record.purpose],
            "is_placeholder": record.is_placeholder,
            "copy_id": f"dns-{index}",
        }
        for index, record in enumerate(view.dns_records)
    ]


def simulator_rows(view: SesWizardView) -> list[dict[str, object]]:
    done = {
        SimulatorKind.SUCCESS: view.state.simulator_success_at,
        SimulatorKind.BOUNCE: view.state.simulator_bounce_at,
        SimulatorKind.COMPLAINT: view.state.simulator_complaint_at,
    }
    return [
        {
            "label": copy.SIMULATOR_KIND_LABELS[kind.value],
            "address": kind.address,
            "done": done[kind] is not None,
            "state_label": copy.STATE_LABELS["done" if done[kind] else "todo"],
        }
        for kind in SimulatorKind
    ]


def quota_line(view: SesWizardView) -> str:
    account = view.checks.account
    if not isinstance(account, Ok):
        return ""
    snapshot = account.value
    return copy.quota_text(
        snapshot.production_access,
        snapshot.max_24_hour_send,
        snapshot.max_send_rate,
        snapshot.sent_last_24_hours,
    )


@dataclass(frozen=True)
class StepPage:
    step: int
    errors: tuple[ConfigFieldError, ...] = ()
    notice_key: str = ""


def wizard_context(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    page: StepPage,
) -> dict[str, object]:
    step = page.step
    view = deps.ses_wizard.view(user.email)
    rows = step_rows(view, step)
    error_texts = [
        copy.field_error(error.field, error.kind.value) for error in page.errors
    ]
    context = client_context(deps, request, user, "ses")
    context.update(
        {
            "heading": copy.WIZARD_HEADING,
            "intro": copy.WIZARD_INTRO,
            "step": step,
            "step_title": copy.STEP_TITLES[step],
            "steps": rows,
            "current_row": rows[step - 1],
            "notice": copy.notice_text(page.notice_key),
            "errors": error_texts,
            "is_fake": view.is_fake,
            "fake_banner": copy.FAKE_MODE_BANNER,
            "settings_missing": view.config is None,
            "settings_missing_banner": copy.SETTINGS_MISSING_BANNER,
            "check_again": copy.CHECK_AGAIN,
            "back_button": copy.BACK_BUTTON,
            "continue_button": copy.CONTINUE_BUTTON,
            "copy_button": copy.COPY_BUTTON,
            "copied_text": copy.COPIED_TEXT,
            "region_intro": copy.REGION_INTRO,
            "region_label": copy.REGION_LABEL,
            "region_save": copy.REGION_SAVE,
            "regions": region_options(view.region),
            "subdomain_intro": copy.SUBDOMAIN_INTRO,
            "subdomain_label": copy.SUBDOMAIN_LABEL,
            "subdomain_save": copy.SUBDOMAIN_SAVE,
            "subdomain": view.subdomain,
            "dns_heading": copy.DNS_HEADING,
            "dns_type_col": copy.DNS_TYPE_COL,
            "dns_host_col": copy.DNS_HOST_COL,
            "dns_value_col": copy.DNS_VALUE_COL,
            "dns_purpose_col": copy.DNS_PURPOSE_COL,
            "dns_records": dns_rows(view),
            "dkim_placeholder": any(
                record.is_placeholder for record in view.dns_records
            ),
            "dkim_placeholder_note": copy.DKIM_PLACEHOLDER_NOTE,
            "spf_note": copy.SPF_NOTE,
            "dmarc_note": copy.DMARC_NOTE,
            "inboxes_intro": copy.INBOXES_INTRO,
            "sign_in_label": copy.SIGN_IN_INBOX_LABEL,
            "sign_in_email": user.email.value,
            "test_inbox_label": copy.TEST_INBOX_LABEL,
            "test_inbox_help": copy.TEST_INBOX_HELP,
            "test_inbox": view.state.test_inbox,
            "inboxes_save": copy.INBOXES_SAVE,
            "production_intro": copy.PRODUCTION_INTRO,
            "production_unlocked": view.production_unlocked,
            "production_locked": copy.PRODUCTION_LOCKED,
            "mail_type_label": copy.MAIL_TYPE_LABEL,
            "mail_type_text": copy.MAIL_TYPE_TEXT,
            "website_label": copy.WEBSITE_LABEL,
            "website_url": view.state.website_url,
            "use_case_label": copy.USE_CASE_LABEL,
            "production_text": view.production_text,
            "production_requested_label": copy.PRODUCTION_REQUESTED_LABEL,
            "production_requested": view.state.production_requested_at is not None,
            "production_save": copy.PRODUCTION_SAVE,
            "quota_heading": copy.QUOTA_HEADING,
            "quota_line": quota_line(view),
            "credentials_intro": copy.CREDENTIALS_INTRO,
            "policy_label": copy.POLICY_LABEL,
            "iam_policy": view.iam_policy,
            "access_key_label": copy.ACCESS_KEY_LABEL,
            "access_key_id": access_key_id(view),
            "secret_label": copy.SECRET_LABEL,
            "secret_help": copy.SECRET_HELP,
            "secret_state": (
                messages.SES_SECRET_STORED
                if view.secret_stored
                else messages.SES_SECRET_MISSING
            ),
            "credentials_save": copy.CREDENTIALS_SAVE,
            "simulator_intro": copy.SIMULATOR_INTRO,
            "simulator_rows": simulator_rows(view),
            "simulator_send": copy.SIMULATOR_SEND,
            "simulator_passed": all(row["done"] for row in simulator_rows(view)),
            "simulator_passed_text": copy.SIMULATOR_PASSED,
            "simulator_error": simulator_error(view),
        }
    )
    return context


def region_options(current: str) -> list[dict[str, object]]:
    regions = list(SES_REGIONS)
    if current and current not in regions:
        regions.insert(0, current)
    return [{"value": region, "selected": region == current} for region in regions]


def access_key_id(view: SesWizardView) -> str:
    config = view.config
    if config is None or config.ses_access_key_id is None:
        return ""
    return config.ses_access_key_id.value


def simulator_error(view: SesWizardView) -> str:
    code = view.state.simulator_error_code
    if not code:
        return ""
    return f"{copy.SIMULATOR_FAILED_PREFIX} SES reported: {code}."


def render_step(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    page: StepPage,
) -> HTMLResponse:
    context = wizard_context(deps, request, user, page)
    return render_page("ses_setup.html", HTTP_OK, context)


def make_wizard_home(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., Response]:
    def wizard_home(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        return redirect(f"/ses-setup/{deps.ses_wizard.current_step()}")

    return wizard_home


def make_wizard_step(
    deps: "AppDeps", require_client: Callable[[Request], SessionUser]
) -> Callable[..., HTMLResponse]:
    def wizard_step(
        request: Request,
        step: int,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> HTMLResponse:
        if step not in {item.value for item in WizardStep}:
            raise StarletteHTTPException(status_code=HTTP_NOT_FOUND)
        return render_step(
            deps,
            request,
            user,
            StepPage(step, notice_key=request.query_params.get("notice", "")),
        )

    return wizard_step


def form_value(form: Mapping[str, object], name: str) -> str:
    value = form.get(name, "")
    return value if isinstance(value, str) else ""


def make_submit(
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    action: str,
) -> Callable[..., Awaitable[Response]]:
    async def submit(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        form = dict(await request.form())
        return handle_submit(deps, request, user, action, form)

    return submit


def handle_submit(
    deps: "AppDeps",
    request: Request,
    user: SessionUser,
    action: str,
    form: Mapping[str, object],
) -> Response:
    service = deps.ses_wizard
    if action == "goto":
        step = parse_step(form_value(form, "step"))
        service.goto_step(step)
        return redirect(f"/ses-setup/{step}")
    if action == "simulator":
        result = service.run_simulator()
        if isinstance(result, Ok):
            return redirect("/ses-setup/6?notice=simulator_sent")
        return render_step(deps, request, user, StepPage(6))
    step, notice, saved = save_action(deps, action, form)
    if isinstance(saved, Ok):
        return redirect(f"/ses-setup/{step + 1}?notice={notice}")
    return render_step(deps, request, user, StepPage(step, saved.error))


def save_action(
    deps: "AppDeps", action: str, form: Mapping[str, object]
) -> tuple[int, str, Result[None, tuple[ConfigFieldError, ...]]]:
    service = deps.ses_wizard
    if action == "region":
        return 1, "region_saved", service.save_region(form_value(form, "region"))
    if action == "subdomain":
        return (
            2,
            "subdomain_saved",
            service.save_subdomain(form_value(form, "sending_subdomain")),
        )
    if action == "test-inboxes":
        return (
            3,
            "test_inbox_saved",
            service.save_test_inbox(form_value(form, "test_inbox")),
        )
    if action == "production":
        return (
            4,
            "production_saved",
            service.save_production(
                form_value(form, "website_url"),
                form_value(form, "production_requested") == "1",
            ),
        )
    return (
        5,
        "credentials_saved",
        service.save_credentials(
            form_value(form, "ses_access_key_id"),
            form_value(form, "ses_secret"),
        ),
    )


def parse_step(raw: str) -> int:
    try:
        return max(1, min(6, int(raw)))
    except ValueError:
        return 1


def create_ses_wizard_router(deps: "AppDeps") -> APIRouter:
    require_client = make_require_client(deps)
    require_csrf = make_require_csrf(deps)
    router = APIRouter()
    router.add_api_route(
        "/ses-setup",
        make_wizard_home(deps, require_client),
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/ses-setup/{step}",
        make_wizard_step(deps, require_client),
        methods=["GET"],
        response_class=HTMLResponse,
        dependencies=[Depends(require_client)],
    )
    for action in (
        "region",
        "subdomain",
        "test-inboxes",
        "production",
        "credentials",
        "simulator",
        "goto",
    ):
        router.add_api_route(
            f"/ses-setup/{action}",
            make_submit(deps, require_client, action),
            methods=["POST"],
            response_class=HTMLResponse,
            dependencies=[Depends(require_client), Depends(require_csrf)],
        )
    return router
