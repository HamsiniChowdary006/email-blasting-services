import ast
from pathlib import Path

from tools.checks.common import relative_name

SES_METHODS = {
    "send_email",
    "send_raw_email",
    "send_message",
    "send_bulk_email",
    "get_email_identity",
    "get_account",
    "create_email_identity",
    "delete_email_identity",
    "list_email_identities",
    "put_email_identity_mail_from_attributes",
    "get_send_quota",
    "verify_email_identity",
    "verify_domain_identity",
    "get_identity_verification_attributes",
    "get_identity_dkim_attributes",
}
GATEWAY_VARIABLES = {"gateway", "mail_gateway"}
SES_CALL_SITES = frozenset(
    {
        "src/mailer/infra/mail/ses_gateway.py",
        "src/service/infra/otp_mail.py",
    }
)


def inspect_source(path: Path, root: Path) -> list[str]:
    module = ast.parse(path.read_text(encoding="utf-8"))
    name = relative_name(path, root)
    return [
        failure
        for node in ast.walk(module)
        if isinstance(node, ast.Call)
        for failure in inspect_call(node, name)
    ]


def inspect_call(node: ast.Call, filename: str) -> list[str]:
    if not isinstance(node.func, ast.Attribute):
        return []
    method = node.func.attr
    failures: list[str] = []
    if method in SES_METHODS and filename not in SES_CALL_SITES:
        failures.append(
            f"{filename}:{node.lineno}: Call SES only from "
            "mailer/infra/mail/ses_gateway.py (campaign mail) or "
            "service/infra/otp_mail.py (account OTP mail) instead."
        )
    if method == "send" and is_gateway_call(node.func.value):
        allowed = (
            "src/mailer/application/sending.py",
            "src/mailer/infra/mail/configured_gateway.py",
        )
        if filename not in allowed:
            failures.append(
                f"{filename}:{node.lineno}: Call MailGateway only from "
                "application/sending.py instead."
            )
    return failures


def is_gateway_call(node: ast.expr) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name) and node.id in GATEWAY_VARIABLES


def check(root: Path) -> list[str]:
    failures: list[str] = []
    for package in ("mailer", "service"):
        source_root = root / "src" / package
        if source_root.exists():
            failures.extend(
                failure
                for path in source_root.rglob("*.py")
                for failure in inspect_source(path, root)
            )
    return failures
