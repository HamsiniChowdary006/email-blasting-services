import ast
import re
from pathlib import Path

from tools.checks.common import python_files, relative_name

SAFE_FILTER = re.compile(r"\|\s*safe\b")
AUTOESCAPE_DISABLED = re.compile(r"autoescape\s*=\s*(?:False|false)\b")


def inspect_template(path: Path, root: Path) -> list[str]:
    failures: list[str] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if SAFE_FILTER.search(line) or AUTOESCAPE_DISABLED.search(line):
            failures.append(
                f"{relative_name(path, root)}:{line_number}: Keep template "
                "autoescaping enabled and remove the safe filter instead."
            )
    return failures


def inspect_python(path: Path, root: Path) -> list[str]:
    module = ast.parse(path.read_text(encoding="utf-8"))
    filename = relative_name(path, root)
    failures: list[str] = []
    for node in ast.walk(module):
        if not isinstance(node, ast.Call):
            continue
        if any(
            keyword.arg == "autoescape"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is False
            for keyword in node.keywords
        ):
            failures.append(
                f"{filename}:{node.lineno}: Keep Jinja autoescaping enabled instead."
            )
    return failures


def check(root: Path) -> list[str]:
    templates = root / "src" / "mailer" / "web" / "templates"
    source = root / "src" / "mailer"
    template_failures = (
        [
            failure
            for path in templates.rglob("*")
            if path.is_file()
            for failure in inspect_template(path, root)
        ]
        if templates.exists()
        else []
    )
    python_failures = (
        [
            failure
            for path in python_files(source)
            for failure in inspect_python(path, root)
        ]
        if source.exists()
        else []
    )
    return template_failures + python_failures
