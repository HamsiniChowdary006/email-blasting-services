import ast
from pathlib import Path

from tools.checks.common import python_files, relative_name

FORBIDDEN_CALLS = {
    "datetime.datetime.now",
    "datetime.datetime.utcnow",
    "datetime.now",
    "datetime.utcnow",
    "time.time",
    "time.sleep",
    "builtins.print",
    "print",
    "builtins.eval",
    "eval",
    "builtins.exec",
    "exec",
    "os.system",
    "os.getenv",
}
FORBIDDEN_IMPORTS = {"pickle", "subprocess"}
CLOCK_AND_RANDOM_CALLS = {
    "datetime.datetime.now",
    "datetime.datetime.utcnow",
    "datetime.now",
    "datetime.utcnow",
    "time.time",
    "time.sleep",
}


def module_name(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def aliases_for_import(node: ast.AST) -> dict[str, str]:
    if isinstance(node, ast.Import):
        return {
            item.asname or item.name.split(".", maxsplit=1)[0]: item.name
            if item.asname
            else item.name.split(".", maxsplit=1)[0]
            for item in node.names
        }
    if isinstance(node, ast.ImportFrom) and node.module:
        return {
            item.asname or item.name: f"{node.module}.{item.name}"
            for item in node.names
        }
    return {}


def imported_aliases(module: ast.Module) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(module):
        aliases.update(aliases_for_import(node))
    return aliases


def normalized_name(name: str, aliases: dict[str, str]) -> str:
    first = name.split(".", maxsplit=1)[0]
    return aliases.get(first, first) + name[len(first) :]


def imported_modules(node: ast.AST) -> list[tuple[int, str]]:
    if isinstance(node, ast.Import):
        return [(node.lineno, item.name) for item in node.names]
    if isinstance(node, ast.ImportFrom) and node.module:
        return [(node.lineno, node.module)]
    return []


def inspect_imports(module: ast.Module, filename: str) -> list[str]:
    return [
        f"{filename}:{line_number}: Avoid {module_name.split('.', maxsplit=1)[0]}; "
        "use a typed port or a validated data format instead."
        for node in ast.walk(module)
        for line_number, module_name in imported_modules(node)
        if forbidden_import(module_name, filename)
    ]


def forbidden_import(module_name: str, filename: str) -> bool:
    root_name = module_name.split(".", maxsplit=1)[0]
    allowed_git_check = (
        root_name == "subprocess" and filename == "tools/checks/env_files.py"
    )
    return root_name in FORBIDDEN_IMPORTS and not allowed_git_check


def inspect_call(
    node: ast.Call,
    filename: str,
    aliases: dict[str, str],
    is_domain_or_application: bool,
    is_config: bool,
) -> list[str]:
    call_name = module_name(node.func)
    normalized = normalized_name(call_name, aliases)
    if normalized in FORBIDDEN_CALLS:
        if normalized == "os.getenv" and is_config:
            return []
        if normalized in CLOCK_AND_RANDOM_CALLS and not is_domain_or_application:
            return []
        return [
            f"{filename}:{node.lineno}: Replace {call_name} with the Clock, Rng, "
            "or structured logging port instead."
        ]
    if normalized.startswith("random.") and is_domain_or_application:
        return [
            f"{filename}:{node.lineno}: Replace random calls with the Rng port instead."
        ]
    return []


def inspect_environment_reads(
    module: ast.Module,
    filename: str,
    aliases: dict[str, str],
    is_config: bool,
) -> list[str]:
    if is_config:
        return []
    failures: list[str] = []
    for node in ast.walk(module):
        if (
            isinstance(node, ast.Attribute)
            and normalized_name(module_name(node), aliases) == "os.environ"
        ):
            failures.append(
                f"{filename}:{node.lineno}: Read environment settings in "
                "config.py instead."
            )
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and normalized_name(node.value.id, aliases) == "os.environ"
        ):
            failures.append(
                f"{filename}:{node.lineno}: Read environment settings in "
                "config.py instead."
            )
    return failures


def inspect_calls(
    module: ast.Module,
    filename: str,
    aliases: dict[str, str],
    is_domain_or_application: bool,
    is_config: bool,
) -> list[str]:
    return [
        failure
        for node in ast.walk(module)
        if isinstance(node, ast.Call)
        for failure in inspect_call(
            node, filename, aliases, is_domain_or_application, is_config
        )
    ]


def inspect_source(path: Path, root: Path) -> list[str]:
    module = ast.parse(path.read_text(encoding="utf-8"))
    filename = relative_name(path, root)
    is_domain_or_application = filename.startswith(
        (
            "src/mailer/domain/",
            "src/mailer/application/",
            "src/service/domain/",
            "src/service/application/",
        )
    )
    is_config = filename in ("src/mailer/config.py", "src/service/config.py")
    aliases = imported_aliases(module)
    failures = inspect_imports(module, filename)
    failures.extend(
        inspect_calls(module, filename, aliases, is_domain_or_application, is_config)
    )
    failures.extend(inspect_environment_reads(module, filename, aliases, is_config))
    return failures


def check(root: Path) -> list[str]:
    return [
        failure for path in python_files(root) for failure in inspect_source(path, root)
    ]
