import io
import re
import tokenize
from pathlib import Path

from tools.checks.common import python_files, relative_name

ALLOWED_COMMENTS = (
    re.compile(r"# type: ignore\[[A-Za-z0-9_-]+\]"),
    re.compile(r"# noqa: [A-Z][A-Z0-9,]+"),
    re.compile(r"# pragma: no cover"),
)


def inspect_source(path: Path, root: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    failures: list[str] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        if any(pattern.fullmatch(token.string) for pattern in ALLOWED_COMMENTS):
            continue
        failures.append(
            f"{relative_name(path, root)}:{token.start[0]}: Move the reason into a "
            "name, a type, a test, or docs/ADR/ instead."
        )
    return failures


def check(root: Path) -> list[str]:
    return [
        failure for path in python_files(root) for failure in inspect_source(path, root)
    ]
