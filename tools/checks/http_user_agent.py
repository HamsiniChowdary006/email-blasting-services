import ast
from pathlib import Path

from tools.checks.common import python_files, relative_name

HELPER = "src/mailer/infra/system/http_client.py"
MESSAGE = (
    "Build outbound HTTP requests with http_request from "
    "mailer.infra.system.http_client so the ClaimsMailer User-Agent is "
    "always sent; providers block the default Python-urllib agent."
)


def inspect_source(path: Path, root: Path) -> list[str]:
    relative = relative_name(path, root)
    if relative == HELPER or not relative.startswith("src/"):
        return []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
    failures: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and is_raw_request_call(node):
            failures.append(f"{relative}:{node.lineno}: {MESSAGE}")
    return failures


def is_raw_request_call(node: ast.Call) -> bool:
    name = dotted_name(node.func)
    if name.endswith("urllib.request.Request") or name == "Request":
        return True
    if name.endswith("urllib.request.urlopen") or name == "urlopen":
        return not node.args or not isinstance(node.args[0], ast.Name)
    return False


def dotted_name(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def check(root: Path) -> list[str]:
    failures: list[str] = []
    for path in python_files(root / "src"):
        failures.extend(inspect_source(path, root))
    return failures
