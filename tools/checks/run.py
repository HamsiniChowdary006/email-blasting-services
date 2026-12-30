import sys
from pathlib import Path
from typing import Callable

from tools.checks import (
    activation_gate,
    banned_calls,
    daily_cap,
    deps_allowlist,
    desktop_packaging,
    download_site,
    env_files,
    header_navigation,
    http_user_agent,
    import_contracts,
    licence_failure_detail,
    light_default_theme,
    limits,
    no_comments,
    no_safe_filter,
    render_blueprint,
    secret_fixtures,
    ses_send_choices,
    single_send_site,
    sql_literals,
)
from tools.checks.common import repository_root

CHECKS: tuple[Callable[[Path], list[str]], ...] = (
    activation_gate.check,
    no_comments.check,
    single_send_site.check,
    banned_calls.check,
    import_contracts.check,
    sql_literals.check,
    no_safe_filter.check,
    deps_allowlist.check,
    desktop_packaging.check,
    download_site.check,
    env_files.check,
    limits.check,
    daily_cap.check,
    light_default_theme.check,
    header_navigation.check,
    http_user_agent.check,
    licence_failure_detail.check,
    render_blueprint.check,
    secret_fixtures.check,
    ses_send_choices.check,
)


def main() -> int:
    failures = [failure for check in CHECKS for failure in check(repository_root())]
    for failure in failures:
        sys.stdout.write(f"{failure}\n")
    if failures:
        return 1
    sys.stdout.write("Custom checks passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
