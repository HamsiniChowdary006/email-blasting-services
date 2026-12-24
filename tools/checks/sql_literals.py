import ast
from pathlib import Path

from tools.checks.common import python_files, relative_name

EXEMPT_ADAPTERS = frozenset(
    {
        "src/mailer/infra/db/migrator.py",
        "src/service/infra/db.py",
        "src/service/infra/postgres_db.py",
        "tests/unit/test_service_postgres_db.py",
    }
)


def inspect_source(path: Path, root: Path) -> list[str]:
    if relative_name(path, root) in EXEMPT_ADAPTERS:
        return []
    module = ast.parse(path.read_text(encoding="utf-8"))
    filename = relative_name(path, root)
    failures: list[str] = []
    for node in ast.walk(module):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"execute", "executemany"}:
            continue
        if not node.args or not isinstance(node.args[0], ast.Constant):
            failures.append(
                f"{filename}:{node.lineno}: Pass SQL as a string literal and bind "
                "values with parameters instead."
            )
        elif not isinstance(node.args[0].value, str):
            failures.append(
                f"{filename}:{node.lineno}: Pass SQL as a string literal and bind "
                "values with parameters instead."
            )
    return failures


def check(root: Path) -> list[str]:
    return [
        failure for path in python_files(root) for failure in inspect_source(path, root)
    ]
