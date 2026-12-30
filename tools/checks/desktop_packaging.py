import ast
import re
import tomllib
from pathlib import Path

REQUIRED_DATAS = (
    ("mailer/web/templates", "src/mailer/web/templates"),
    ("mailer/web/static", "src/mailer/web/static"),
    ("mailer/infra/db/migrations", "src/mailer/infra/db/migrations"),
)
WORKFLOW_REQUIREMENTS = (
    "permissions:\n  contents: read",
    "runs-on: windows-latest",
    "packaging/claims-mailer.spec",
    "packaging\\claims-mailer.iss",
    "SHA256SUMS.txt",
    "tools.verify_bundle",
    "BUNDLE-MANIFEST.txt",
    "Get-FileHash",
    "/healthz",
    "not_signed_in",
    "actions/upload-artifact@v4",
)
INSTALLER_REQUIREMENTS = (
    "PrivilegesRequired=lowest",
    "dist\\ClaimsMailer\\*",
    "ClaimsMailer.exe",
)


def check(root: Path) -> list[str]:
    failures: list[str] = []
    failures.extend(check_spec(root))
    failures.extend(check_workflow(root))
    failures.extend(check_installer(root))
    return failures


def read_required(root: Path, relative: str, failures: list[str]) -> str:
    path = root / relative
    if not path.exists():
        failures.append(f"{relative}:1: Create this desktop packaging file instead.")
        return ""
    return path.read_text(encoding="utf-8")


def check_spec(root: Path) -> list[str]:
    failures: list[str] = []
    relative = "packaging/claims-mailer.spec"
    source = read_required(root, relative, failures)
    if not source:
        return failures
    try:
        ast.parse(source)
    except SyntaxError:
        failures.append(f"{relative}:1: Keep the PyInstaller spec parseable instead.")
        return failures
    for destination, source_directory in REQUIRED_DATAS:
        if destination not in source:
            failures.append(
                f"{relative}:1: Bundle {destination} as PyInstaller data instead."
            )
        if not (root / source_directory).is_dir():
            failures.append(
                f"{source_directory}:1: Keep the bundled resource directory instead."
            )
    for requirement in (
        "console=False",
        "exclude_binaries=True",
        "COLLECT(",
        "desktop_entry.py",
        "debug=False",
        "noarchive=False",
        "optimize=2",
        "disable_windowed_traceback=True",
        "upx=False",
        '"service"',
        '"mailer.seed_demo"',
    ):
        if requirement not in source:
            failures.append(
                f"{relative}:1: Keep the onedir windowed bundle setting "
                f"{requirement} instead."
            )
    return failures


def check_workflow(root: Path) -> list[str]:
    failures: list[str] = []
    staged = "packaging/build-windows.yml"
    source = read_required(root, staged, failures)
    if not source:
        return failures
    for requirement in WORKFLOW_REQUIREMENTS:
        if requirement not in source:
            failures.append(
                f"{staged}:1: Keep the Windows build step {requirement} instead."
            )
    if "pyinstaller==" in source.lower():
        failures.append(
            f"{staged}:1: Install PyInstaller from the pinned build extra instead."
        )
    live = root / ".github" / "workflows" / "build-windows.yml"
    if live.exists():
        live_source = live.read_text(encoding="utf-8")
        if without_permissions(live_source) != without_permissions(source):
            failures.append(
                ".github/workflows/build-windows.yml:1: Keep the live Windows "
                "workflow identical to packaging/build-windows.yml instead."
            )
        if "permissions:" in live_source and (
            "permissions:\n  contents: read" not in live_source
        ):
            failures.append(
                ".github/workflows/build-windows.yml:1: Keep workflow "
                "permissions at contents: read instead."
            )
    return failures


def without_permissions(source: str) -> str:
    return source.replace("permissions:\n  contents: read\n\n", "")


def check_installer(root: Path) -> list[str]:
    failures: list[str] = []
    relative = "packaging/claims-mailer.iss"
    source = read_required(root, relative, failures)
    if not source:
        return failures
    for requirement in INSTALLER_REQUIREMENTS:
        if requirement not in source:
            failures.append(
                f"{relative}:1: Keep the installer setting {requirement} instead."
            )
    version = project_version(root)
    if version and f'#define AppVersion "{version}"' not in source:
        failures.append(
            f"{relative}:1: Match AppVersion to pyproject version {version} instead."
        )
    if re.search(r"\[UninstallDelete\][^\[]*localappdata", source, re.IGNORECASE):
        failures.append(
            f"{relative}:1: Keep user app-data on uninstall instead of deleting it."
        )
    return failures


def project_version(root: Path) -> str:
    pyproject = root / "pyproject.toml"
    if not pyproject.exists():
        return ""
    configuration = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    version = configuration.get("project", {}).get("version", "")
    return version if isinstance(version, str) else ""
