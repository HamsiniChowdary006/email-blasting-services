from pathlib import Path

from tools.checks import (
    banned_calls,
    deps_allowlist,
    desktop_packaging,
    http_user_agent,
    licence_failure_detail,
    limits,
    no_comments,
    no_safe_filter,
    single_send_site,
    sql_literals,
)


def test_no_comments_rejects_unapproved_comment(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text("value = 1  # reason\n", encoding="utf-8")

    assert no_comments.inspect_source(sample, tmp_path)


def test_single_send_site_rejects_gateway_call_outside_use_case(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "routes.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("gateway.send(message)\n", encoding="utf-8")

    assert single_send_site.inspect_source(sample, tmp_path)


def test_single_send_site_allows_only_the_configured_gateway_delegate(
    tmp_path: Path,
) -> None:
    allowed = tmp_path / "src" / "mailer" / "infra" / "mail" / "configured_gateway.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text("gateway.send(message)\n", encoding="utf-8")
    rejected = tmp_path / "src" / "mailer" / "infra" / "db" / "repository.py"
    rejected.parent.mkdir(parents=True)
    rejected.write_text("gateway.send(message)\n", encoding="utf-8")

    assert not single_send_site.inspect_source(allowed, tmp_path)
    assert single_send_site.inspect_source(rejected, tmp_path)


def test_single_send_site_rejects_ses_call_outside_adapter(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "routes.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("client.send_email(Message=message)\n", encoding="utf-8")

    assert single_send_site.inspect_source(sample, tmp_path)


def test_banned_calls_rejects_clock_read_in_domain(tmp_path: Path) -> None:
    sample = tmp_path / "src" / "mailer" / "domain" / "clock.py"
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "from datetime import datetime\nvalue = datetime.now()\n",
        encoding="utf-8",
    )

    assert banned_calls.inspect_source(sample, tmp_path)


def test_banned_calls_rejects_direct_environment_read(tmp_path: Path) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "settings.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("import os\nvalue = os.getenv('KEY')\n", encoding="utf-8")

    assert banned_calls.inspect_source(sample, tmp_path)


def test_sql_literals_rejects_computed_statement(tmp_path: Path) -> None:
    sample = tmp_path / "repository.py"
    sample.write_text(
        "connection.execute('SELECT ' + column)\n",
        encoding="utf-8",
    )

    assert sql_literals.inspect_source(sample, tmp_path)


def test_sql_literals_exempts_only_the_database_adapters(tmp_path: Path) -> None:
    adapters = [
        tmp_path / "src" / "mailer" / "infra" / "db" / "migrator.py",
        tmp_path / "src" / "service" / "infra" / "db.py",
        tmp_path / "src" / "service" / "infra" / "postgres_db.py",
        tmp_path / "tests" / "unit" / "test_service_postgres_db.py",
    ]
    others = [
        tmp_path / "src" / "mailer" / "infra" / "db" / "repository.py",
        tmp_path / "src" / "service" / "infra" / "repositories.py",
    ]
    for path in adapters + others:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("connection.execute(statement)\n", encoding="utf-8")

    for path in adapters:
        assert sql_literals.inspect_source(path, tmp_path) == []
    for path in others:
        assert sql_literals.inspect_source(path, tmp_path)


def test_no_safe_filter_rejects_unsafe_template(tmp_path: Path) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "templates" / "page.html"
    sample.parent.mkdir(parents=True)
    sample.write_text("{{ content | safe }}\n", encoding="utf-8")

    assert no_safe_filter.inspect_template(sample, tmp_path)


def test_no_safe_filter_rejects_disabled_environment_autoescape(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "templates.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("Environment(autoescape=False)\n", encoding="utf-8")

    assert no_safe_filter.inspect_python(sample, tmp_path)


def test_deps_allowlist_rejects_unlisted_dependency(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["example==1.0"]\n'
        "[project.optional-dependencies]\ndev = []\n",
        encoding="utf-8",
    )
    (tmp_path / "ALLOWED_DEPS.txt").write_text(
        "runtime:\nexample==1.0\ndevelopment:\n",
        encoding="utf-8",
    )
    assert deps_allowlist.check(tmp_path) == []
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["example==1.0", "unlisted==2.0"]\n'
        "[project.optional-dependencies]\ndev = []\n",
        encoding="utf-8",
    )

    assert deps_allowlist.check(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["example==2.0"]\n'
        "[project.optional-dependencies]\ndev = []\n",
        encoding="utf-8",
    )

    assert deps_allowlist.check(tmp_path)


def test_limits_rejects_any_todo_complexity_and_parameter_overflow(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "sample.py"
    complexity = "\n".join("    if True: pass" for _ in range(10))
    marker = "TO" + "DO"
    sample.write_text(
        "from typing import Any\n"
        f"def target(a, b, c, d, e, f) -> Any:\n{complexity}\n{marker}\n",
        encoding="utf-8",
    )

    failures = limits.inspect_source(sample, tmp_path)
    assert any("parameters" in failure for failure in failures)
    assert any("complexity" in failure for failure in failures)
    assert any("unfinished work markers" in failure for failure in failures)
    assert any("Any" in failure for failure in failures)


def test_deps_allowlist_covers_build_dependency_group(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\ndependencies = []\n"
        "[project.optional-dependencies]\n"
        'dev = []\nbuild = ["pyinstaller==6.21.0"]\n',
        encoding="utf-8",
    )
    (tmp_path / "ALLOWED_DEPS.txt").write_text(
        "runtime:\ndevelopment:\nbuild:\npyinstaller==6.21.0\n",
        encoding="utf-8",
    )
    assert deps_allowlist.check(tmp_path) == []

    (tmp_path / "ALLOWED_DEPS.txt").write_text(
        "runtime:\ndevelopment:\nbuild:\n", encoding="utf-8"
    )

    assert deps_allowlist.check(tmp_path)


def test_desktop_packaging_rejects_missing_bundle_data(tmp_path: Path) -> None:
    spec = tmp_path / "packaging" / "claims-mailer.spec"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "console = False\nexclude_binaries = True\nCOLLECT()\n", encoding="utf-8"
    )

    failures = desktop_packaging.check(tmp_path)

    assert any("mailer/web/templates" in failure for failure in failures)
    assert any("build-windows.yml" in failure for failure in failures)
    assert any("claims-mailer.iss" in failure for failure in failures)


def test_single_send_site_rejects_ses_read_calls_outside_adapter(
    tmp_path: Path,
) -> None:
    for method in ("get_email_identity", "get_account", "create_email_identity"):
        sample = tmp_path / "src" / "mailer" / "web" / "routes.py"
        sample.parent.mkdir(parents=True, exist_ok=True)
        sample.write_text(f"client.{method}()\n", encoding="utf-8")

        assert single_send_site.inspect_source(sample, tmp_path), method


def test_single_send_site_allows_ses_calls_only_in_ses_gateway(
    tmp_path: Path,
) -> None:
    allowed = tmp_path / "src" / "mailer" / "infra" / "mail" / "ses_gateway.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text(
        "client.get_email_identity(EmailIdentity=identity)\n"
        "client.get_account()\n"
        "client.send_email(FromEmailAddress=sender)\n",
        encoding="utf-8",
    )

    assert single_send_site.inspect_source(allowed, tmp_path) == []


def test_single_send_site_covers_service_tree(tmp_path: Path) -> None:
    allowed = tmp_path / "src" / "service" / "infra" / "otp_mail.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text("client.send_email(FromEmailAddress=sender)\n", encoding="utf-8")
    rejected = tmp_path / "src" / "service" / "web" / "routes.py"
    rejected.parent.mkdir(parents=True)
    rejected.write_text(
        "client.send_email(FromEmailAddress=sender)\n", encoding="utf-8"
    )
    assert single_send_site.inspect_source(allowed, tmp_path) == []
    assert single_send_site.inspect_source(rejected, tmp_path)


def test_http_user_agent_rejects_raw_urllib_request(tmp_path: Path) -> None:
    sample = tmp_path / "src" / "service" / "infra" / "client.py"
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "import urllib.request\n"
        "request = urllib.request.Request('https://example.invalid')\n",
        encoding="utf-8",
    )

    assert http_user_agent.inspect_source(sample, tmp_path)


def test_http_user_agent_allows_shared_helper(tmp_path: Path) -> None:
    allowed = tmp_path / "src" / "mailer" / "infra" / "system" / "http_client.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text(
        "import urllib.request\n"
        "request = urllib.request.Request('https://example.invalid')\n",
        encoding="utf-8",
    )

    assert http_user_agent.inspect_source(allowed, tmp_path) == []


def test_licence_failure_detail_rejects_generic_only_notice(tmp_path: Path) -> None:
    sample = tmp_path / "src" / "mailer" / "web" / "messages_setup.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("LICENCE_RETRY_ERROR = 'try again'\n", encoding="utf-8")

    assert licence_failure_detail.inspect_source(sample, tmp_path)
