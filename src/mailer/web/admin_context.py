from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Request

from mailer.application.admin import admin_dashboard
from mailer.application.auth import SessionUser, make_csrf_token
from mailer.domain.records import AuditEntry, LicenseStatus
from mailer.web import messages
from mailer.web.page_context import (
    admin_context,
    admin_csrf_basis,
    format_datetime,
    send_timezone,
)

if TYPE_CHECKING:
    from mailer.web.app import AppDeps


def audit_detail_text(entry: AuditEntry) -> str:
    return ", ".join(f"{key}={value}" for key, value in sorted(entry.detail.items()))


def admin_home_context(
    deps: "AppDeps", request: Request, user: SessionUser, notice_key: str
) -> dict[str, object]:
    data = admin_dashboard(deps.admin)
    timezone = send_timezone(deps)
    token = make_csrf_token(deps.auth, admin_csrf_basis(request))
    context = admin_context(deps, token, admin_signed_in=True)
    suspended = data.license_status is LicenseStatus.SUSPENDED
    context.update(
        {
            "title": messages.ADMIN_TITLE,
            "heading": messages.ADMIN_HEADING,
            "notice": messages.admin_notice_text(notice_key),
            "license_label": messages.LICENSE_LABEL,
            "license_text": (
                messages.LICENSE_SUSPENDED if suspended else messages.LICENSE_ACTIVE
            ),
            "license_suspended": suspended,
            "license_reason": data.license_reason or "",
            "license_changed": (
                messages.license_changed_text(
                    format_datetime(data.license_changed_at, timezone)
                )
                if data.license_changed_at is not None
                else ""
            ),
            "suspend_button": messages.SUSPEND_BUTTON,
            "restore_button": messages.RESTORE_BUTTON,
            "reason_label": messages.REASON_LABEL,
            "suppression_count_label": messages.SUPPRESSION_COUNT_LABEL,
            "suppression_count": data.suppression_count,
            "campaigns_heading": messages.CAMPAIGNS_HEADING,
            "name_col": messages.NAME_COL,
            "status_col": messages.STATUS_COL,
            "recipients_col": messages.RECIPIENTS_COL,
            "created_col": messages.CREATED_COL,
            "campaign_rows": [
                {
                    "name": row.name,
                    "status": messages.campaign_status_label(row.status),
                    "total": row.total,
                    "created": format_datetime(row.created_at, timezone),
                }
                for row in data.campaigns
            ],
            "audit_heading": messages.AUDIT_HEADING,
            "when_col": messages.WHEN_COL,
            "actor_col": messages.ACTOR_COL,
            "action_col": messages.ACTION_COL,
            "detail_col": messages.DETAIL_COL,
            "audit_rows": [
                {
                    "at": format_datetime(entry.at, timezone),
                    "actor": entry.actor,
                    "action": entry.action,
                    "detail": audit_detail_text(entry),
                }
                for entry in data.audit
            ],
            "signed_in_text": messages.signed_in_as(user.email.value),
        }
    )
    return context


@dataclass(frozen=True)
class AdminConfirmPage:
    heading: str
    body: str
    action: str
    confirm_label: str
    hidden_fields: tuple[dict[str, str], ...] = ()


def admin_confirm_context(
    deps: "AppDeps",
    request: Request,
    page: AdminConfirmPage,
) -> dict[str, object]:
    token = make_csrf_token(deps.auth, admin_csrf_basis(request))
    context = admin_context(deps, token, admin_signed_in=True)
    context.update(
        {
            "title": messages.ADMIN_TITLE,
            "heading": page.heading,
            "body": page.body,
            "action": page.action,
            "confirm_label": page.confirm_label,
            "cancel_url": "/admin",
            "cancel_label": messages.GO_BACK,
            "hidden_fields": list(page.hidden_fields),
        }
    )
    return context
