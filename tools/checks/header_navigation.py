from pathlib import Path

HEADER_TEMPLATES = (
    "src/mailer/web/templates/base.html",
    "src/service/web/templates/admin_base.html",
)

BANNED = (
    ('class="steps"', "the numbered step headline in the top bar"),
    ('class="menu"', "the undifferentiated menu row in the top bar"),
    ("&rarr;", "arrow separators in the top bar"),
    ("1 Template", "numbered step labels in the top bar"),
    ("2 Review", "numbered step labels in the top bar"),
)

REQUIRED = (
    ('class="utilities"', "theme toggle and sign out grouped as utilities"),
    ("utility-button", "quiet utility actions separated from navigation"),
    ('class="sidebar', "grouped sidebar navigation when signed in"),
    ('class="primary-nav"', "primary navigation inside the sidebar"),
)


def check(root: Path) -> list[str]:
    failures = []
    for relative in HEADER_TEMPLATES:
        path = root / relative
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for needle, description in BANNED:
            if needle in text:
                failures.append(
                    f"{relative}:1: Remove {description}; the header is "
                    "a grouped sidebar with utilities pinned at the "
                    "bottom (owner direction 2026-12-20)."
                )
        for needle, description in REQUIRED:
            if needle not in text:
                failures.append(
                    f"{relative}:1: Header must keep {description} "
                    "(owner direction 2026-12-20)."
                )
    return failures
