import ast
from pathlib import Path, PurePosixPath

from tools.checks.common import relative_name

LAYER_FORBIDDEN = {
    "mailer.domain": {"mailer.application", "mailer.infra", "mailer.web"},
    "mailer.application": {"mailer.infra", "mailer.web"},
    "mailer.web": {"mailer.infra"},
    "mailer.infra": {"mailer.application", "mailer.web"},
    "service.domain": {"service.application", "service.infra", "service.web"},
    "service.application": {"service.infra", "service.web"},
    "service.web": {"service.infra"},
    "service.infra": {"service.application", "service.web"},
}
THIRD_PARTY_ALLOWED_PREFIXES = {
    "boto3": ("mailer.infra.mail.ses_gateway", "service.infra.otp_mail"),
    "sqlite3": (
        "mailer.infra.db",
        "service.infra.db",
    ),
    "psycopg": ("service.infra.postgres_db",),
    "openpyxl": ("mailer.infra.files",),
    "csv": ("mailer.infra.files",),
}
THIRD_PARTY_MODULES = {
    "boto3": {"boto3", "botocore"},
    "sqlite3": {"sqlite3"},
    "openpyxl": {"openpyxl"},
    "csv": {"csv"},
    "psycopg": {"psycopg"},
}
CONTRACT_NAMES = (
    "domain",
    "application",
    "web",
    "infra",
    "boto3",
    "sqlite3",
    "openpyxl",
    "csv",
    "composition",
    "service-domain",
    "service-application",
    "service-web",
    "service-infra",
    "service-sqlite3",
    "service-boto3",
    "service-psycopg",
)


def module_name(path: PurePosixPath) -> str:
    parts = list(path.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts.pop(0)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def import_violation(importer: str, imported: str, contract: str) -> bool:
    if contract == "composition":
        return composition_violation(importer, imported)
    layer = (
        contract.replace("-", ".", 1)
        if contract.startswith("service-")
        else f"mailer.{contract}"
    )
    if layer in LAYER_FORBIDDEN:
        return layer_violation(importer, imported, layer)
    module = contract.removeprefix("service-")
    return third_party_violation(importer, imported, module)


def layer_violation(importer: str, imported: str, layer: str) -> bool:
    if not importer.startswith(layer + "."):
        return False
    return any(
        imported == forbidden or imported.startswith(forbidden + ".")
        for forbidden in LAYER_FORBIDDEN[layer]
    )


def third_party_violation(importer: str, imported: str, contract: str) -> bool:
    allowed_prefixes = THIRD_PARTY_ALLOWED_PREFIXES[contract]
    root_module = imported.split(".", maxsplit=1)[0]
    is_forbidden_import = root_module in THIRD_PARTY_MODULES[contract]
    return is_forbidden_import and not any(
        importer == prefix or importer.startswith(prefix + ".")
        for prefix in allowed_prefixes
    )


COMPOSITION_ROOTS = frozenset(
    {
        "mailer.bootstrap",
        "mailer.bootstrap_support",
        "mailer.desktop",
        "mailer.seed_demo",
        "service.bootstrap",
        "service.seed_demo",
    }
)


def composition_violation(importer: str, imported: str) -> bool:
    root = importer.split(".", maxsplit=1)[0]
    if root not in ("mailer", "service") or importer in COMPOSITION_ROOTS:
        return False
    imports_infrastructure = package_import(imported, f"{root}.infra")
    imports_web = package_import(imported, f"{root}.web")
    internal_infrastructure = (
        importer.startswith(f"{root}.infra.") and imports_infrastructure
    )
    internal_web = importer.startswith(f"{root}.web.") and imports_web
    return (imports_infrastructure and not internal_infrastructure) or (
        imports_web and not internal_web
    )


def package_import(imported: str, package: str) -> bool:
    return imported == package or imported.startswith(package + ".")


def check(root: Path) -> list[str]:
    source_roots = [root / "src" / "mailer", root / "src" / "service"]
    return [
        failure
        for source_root in source_roots
        if source_root.exists()
        for path in source_root.rglob("*.py")
        for line_number, imported in imports_in(path)
        for failure in import_failures(path, root, line_number, imported)
    ]


def imports_in(path: Path) -> list[tuple[int, str]]:
    module = ast.parse(path.read_text(encoding="utf-8"))
    imports: list[tuple[int, str]] = []
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            imports.extend((node.lineno, item.name) for item in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append((node.lineno, node.module))
    return imports


def import_failures(
    path: Path,
    root: Path,
    line_number: int,
    imported: str,
) -> list[str]:
    importer = module_name(PurePosixPath(relative_name(path, root)))
    violations = [
        contract
        for contract in CONTRACT_NAMES
        if import_violation(importer, imported, contract)
    ]
    return [
        f"{relative_name(path, root)}:{line_number}: Keep {imported} out of "
        f"{importer} and follow the {contract} dependency contract instead."
        for contract in violations
    ]
