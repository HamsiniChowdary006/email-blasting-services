import re
import tomllib
from pathlib import Path

from service.config import service_environment_fields

LOCAL_ONLY_ENV = frozenset(
    {
        "SERVICE_DATABASE_PATH",
        "SERVICE_PORT",
        "SERVICE_PRODUCT_NAME",
        "SERVICE_OTP_REGION",
        "SERVICE_DIDIT_CALLBACK_URL",
        "PORT",
    }
)
HOST_ONLY_ENV = frozenset(
    {"PYTHON_VERSION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"}
)
SERVICE_INDENT = 2
FIELD_INDENT = 4
ENTRY_INDENT = 6
ENTRY_FIELD_INDENT = 8
EXPECTED_SERVICE_COUNT = 2
QUOTED_MIN_LENGTH = 2
SECRET_KEY = re.compile(r"(SECRET|TOKEN|PASSWORD|API_KEY|DATABASE_URL)")
EXPECTED_SERVICE_FIELDS = {
    "type": "web",
    "name": "claims-mailer-accounts",
    "runtime": "python",
    "region": "singapore",
    "plan": "free",
    "buildCommand": "pip install .",
    "startCommand": "python -m service",
    "healthCheckPath": "/healthz",
}
EXPECTED_ENV_VALUES = {
    "SERVICE_ENV": "production",
    "SERVICE_HOST": "0.0.0.0",
    "SERVICE_COOKIE_SECURE": "true",
    "SERVICE_IDENTITY_CHECK_ENABLED": "true",
    "SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS": "30",
}
EXPECTED_STATIC_FIELDS = {
    "type": "web",
    "name": "claims-mailer-download-site",
    "runtime": "static",
    "staticPublishPath": "./site",
}
EXPECTED_HEADERS = frozenset(
    {
        "Content-Security-Policy",
        "Referrer-Policy",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Permissions-Policy",
        "Strict-Transport-Security",
    }
)
EXPECTED_PACKAGE_DATA = {
    "mailer": ("web/templates/*.html", "web/static/*", "infra/db/migrations/*.sql"),
    "service": ("web/templates/*.html",),
}
PYTHON_312 = re.compile(r"^3\.12\.\d+$")


def failure(message: str) -> str:
    return f"render.yaml:1: {message}"


def unquote(value: str) -> str:
    if len(value) >= QUOTED_MIN_LENGTH and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def split_entry(text: str) -> tuple[str, str]:
    key, _, value = text.partition(":")
    return key.strip(), unquote(value.strip())


def parse_blueprint(text: str) -> list[dict[str, object]]:
    services: list[dict[str, object]] = []
    section = ""
    entry: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "services:":
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent == SERVICE_INDENT and line.startswith("- "):
            services.append({"envVars": [], "headers": []})
            section, entry = "", {}
            key, value = split_entry(line[2:])
            services[-1][key] = value
        elif services:
            section, entry = parse_service_line(
                services[-1], section, entry, indent, line
            )
    return services


def parse_service_line(
    service: dict[str, object],
    section: str,
    entry: dict[str, str],
    indent: int,
    line: str,
) -> tuple[str, dict[str, str]]:
    if indent == FIELD_INDENT:
        key, value = split_entry(line)
        if key in ("envVars", "headers"):
            return key, {}
        service[key] = value
        return "", {}
    if indent == ENTRY_INDENT and line.startswith("- ") and section:
        entry = {}
        section_entries = service[section]
        if isinstance(section_entries, list):
            section_entries.append(entry)
        key, value = split_entry(line[2:])
        entry[key] = value
    elif indent == ENTRY_FIELD_INDENT and entry:
        key, value = split_entry(line)
        entry[key] = value
    return section, entry


def entries(service: dict[str, object], section: str) -> list[dict[str, str]]:
    value = service.get(section)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def field_failures(
    service: dict[str, object], expected: dict[str, str], label: str
) -> list[str]:
    return [
        failure(f"Set {label} {key} to {value!r} instead of {service.get(key)!r}.")
        for key, value in expected.items()
        if service.get(key) != value
    ]


def env_failures(service: dict[str, object]) -> list[str]:
    env = {entry.get("key", ""): entry for entry in entries(service, "envVars")}
    known = {name for name, _ in service_environment_fields()} | HOST_ONLY_ENV
    required = (known - LOCAL_ONLY_ENV - HOST_ONLY_ENV) | {"PYTHON_VERSION"}
    failures = [
        failure(f"Declare {name} in the account service envVars instead.")
        for name in sorted(required - set(env))
    ]
    failures += [
        failure(f"Remove unknown env var {name}; it is not a service setting.")
        for name in sorted(set(env) - known)
    ]
    failures += [
        failure(
            f"Set {name} to {value!r} in the Blueprint instead of "
            f"{env.get(name, {}).get('value')!r}."
        )
        for name, value in EXPECTED_ENV_VALUES.items()
        if env.get(name, {}).get("value") != value
    ]
    failures += secret_env_failures(env)
    if not PYTHON_312.match(env.get("PYTHON_VERSION", {}).get("value", "")):
        failures.append(failure("Pin PYTHON_VERSION to a full 3.12.x version instead."))
    if env.get("SERVICE_OTP_PROVIDER", {}).get("value") not in ("resend", "ses"):
        failures.append(failure("Set SERVICE_OTP_PROVIDER to resend or ses instead."))
    return failures


def secret_env_failures(env: dict[str, dict[str, str]]) -> list[str]:
    failures: list[str] = []
    for name, entry in sorted(env.items()):
        if not SECRET_KEY.search(name):
            continue
        if "value" in entry:
            failures.append(
                failure(
                    f"Never commit a value for {name}; use sync: false or "
                    "generateValue: true and set it in the Render dashboard."
                )
            )
        elif entry.get("sync") != "false" and entry.get("generateValue") != "true":
            failures.append(
                failure(f"Declare {name} with sync: false or generateValue: true.")
            )
    return failures


def static_failures(root: Path, service: dict[str, object]) -> list[str]:
    failures = field_failures(service, EXPECTED_STATIC_FIELDS, "download site")
    if not service.get("buildCommand"):
        failures.append(failure("Give the download site a buildCommand instead."))
    headers = {
        entry.get("name", ""): entry.get("value", "")
        for entry in entries(service, "headers")
    }
    failures += [
        failure(f"Serve the {name} header from the download site instead.")
        for name in sorted(EXPECTED_HEADERS - set(headers))
    ]
    if "object-src 'none'" not in headers.get("Content-Security-Policy", ""):
        failures.append(
            failure("Keep object-src 'none' in the download site CSP instead.")
        )
    if not headers.get("Strict-Transport-Security", "").startswith("max-age="):
        failures.append(
            failure("Serve Strict-Transport-Security with max-age instead.")
        )
    if "camera=()" not in headers.get("Permissions-Policy", ""):
        failures.append(failure("Keep the restrictive Permissions-Policy instead."))
    if not (root / "site" / "index.html").exists():
        failures.append(
            failure("Publish ./site only while site/index.html exists instead.")
        )
    return failures


def package_data_failures(root: Path) -> list[str]:
    path = root / "pyproject.toml"
    if not path.exists():
        return ["pyproject.toml:1: Declare package data for templates instead."]
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    declared = data.get("tool", {}).get("setuptools", {}).get("package-data", {})
    return [
        f"pyproject.toml:1: Include {pattern!r} in {package} package-data "
        "so pip install . ships it to the hosted service instead."
        for package, patterns in EXPECTED_PACKAGE_DATA.items()
        for pattern in patterns
        if pattern not in declared.get(package, [])
    ]


def health_route_failures(root: Path) -> list[str]:
    path = root / "src" / "service" / "web" / "app.py"
    if path.exists() and '"/healthz"' in path.read_text(encoding="utf-8"):
        return []
    return [
        "src/service/web/app.py:1: Serve GET /healthz, the route the "
        "Render health check polls, instead."
    ]


def check(root: Path) -> list[str]:
    path = root / "render.yaml"
    if not path.exists():
        return [failure("Create the Render Blueprint instead.")]
    text = path.read_text(encoding="utf-8")
    services = parse_blueprint(text)
    account = [s for s in services if s.get("runtime") == "python"]
    static = [s for s in services if s.get("runtime") == "static"]
    if len(services) != EXPECTED_SERVICE_COUNT or len(account) != 1 or len(static) != 1:
        return [
            failure(
                "Declare exactly one python account service and one static "
                "download site instead."
            )
        ]
    failures = field_failures(account[0], EXPECTED_SERVICE_FIELDS, "account service")
    failures += env_failures(account[0])
    failures += static_failures(root, static[0])
    if re.search(r"^\s*domains:", text, re.MULTILINE):
        failures.append(
            failure(
                "Do not declare custom domains until the owner confirms the "
                "subdomain names; add them in the dashboard instead."
            )
        )
    return failures + package_data_failures(root) + health_route_failures(root)
