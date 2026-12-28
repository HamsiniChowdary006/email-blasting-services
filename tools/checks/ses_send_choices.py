from pathlib import Path

REQUIRED = {
    "src/mailer/web/templates/step2.html": (
        "/send-now/confirm",
        "/schedule/confirm",
        "send_now_button",
        "schedule_button",
    ),
    "src/mailer/domain/ses_setup.py": (
        "ses:SendEmail",
        "ses:SendRawEmail",
        ":identity/*",
        ":configuration-set/*",
    ),
    "src/mailer/application/ses_wizard.py": (
        'detail = f"{error.code}: {error.message}"',
    ),
}
FORBIDDEN = {
    "src/mailer/domain/ses_setup.py": ("ses:FromAddress",),
}
MESSAGE = (
    "Keep Send now and Schedule choices, sandbox-safe SES policy resources "
    "without a FromAddress condition, and full simulator error detail."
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
