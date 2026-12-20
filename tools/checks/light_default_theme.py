from pathlib import Path

STYLESHEETS = (
    "src/mailer/web/static/app.css",
    "src/mailer/web/static/unsubscribe.css",
    "site/assets/site.css",
)


def check(root: Path) -> list[str]:
    failures = []
    for relative in STYLESHEETS:
        path = root / relative
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        if "prefers-color-scheme" in text:
            failures.append(
                f"{relative}:1: The light color-block theme is the default; "
                "dark is opt-in via the theme toggle (data-theme), never "
                "via prefers-color-scheme, so first open matches the "
                "approved design on dark-mode machines."
            )
    return failures
