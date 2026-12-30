from pathlib import Path

REQUIRED = {
    "src/service/domain/activation.py": (
        '"Pending"',
        '"Incomplete"',
        '"Approved"',
        '"Not Approved"',
        "aws_account_name",
        "business_registration_match",
        "branding_authorisation",
        "list_consent_records",
        "reply_mailbox_test",
        "declarations_signed",
        "mismatch_correction",
    ),
    "src/service/application/review.py": ("activation.checklist_blocked",),
    "src/service/application/licensing.py": (
        "activation.notice_issued",
        "activation_notice_pending",
    ),
    "src/service/application/activation.py": ("checklist_complete",),
    "src/mailer/application/ses_wizard.py": (
        "production_unlocked",
        'ConfigFieldError("production"',
    ),
    "src/mailer/web/templates/ses_setup.html": ("production_unlocked",),
}
FORBIDDEN = {
    "src/service/web/serializers.py": (
        '"Not Approved"',
        "activation_notice_pending",
    ),
}
MESSAGE = (
    "Keep exact Pending/Incomplete/Approved/Not Approved activation statuses "
    "in service and admin, checklist sign-off before Approved, Activation "
    "Notice before licence, SES production step locked until then, and the "
    "user-facing status generic."
)


def inspect_source(path: Path, root: Path) -> list[str]:
    relative = path.relative_to(root).as_posix()
    if relative not in REQUIRED and relative not in FORBIDDEN:
        return []
    source = path.read_text(encoding="utf-8")
    failures = [
        f"{relative}: missing {token}: {MESSAGE}"
        for token in REQUIRED.get(relative, ())
        if token not in source
    ]
    failures.extend(
        f"{relative}: forbidden {token}: {MESSAGE}"
        for token in FORBIDDEN.get(relative, ())
        if token in source
    )
    return failures


def check(root: Path) -> list[str]:
    paths = {root / relative for relative in (*REQUIRED, *FORBIDDEN)}
    return [failure for path in paths for failure in inspect_source(path, root)]
