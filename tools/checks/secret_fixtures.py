import ast
import math
import re
from collections import Counter
from pathlib import Path

from tools.checks.common import python_files, relative_name

SECRET_NAME = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|private[_-]?key)", re.IGNORECASE
)
TOKEN_CANDIDATE = re.compile(r"[A-Za-z0-9+/=_-]{28,}")
CLEARLY_FAKE_MARKERS = (
    "test",
    "fake",
    "example",
    "placeholder",
    "change-me",
    "changeme",
    "replace",
    "correct horse",
    "purple monkey",
    "not-a-real",
    "dummy",
    "canary",
    "sample",
)
HEX_DIGEST = re.compile(r"^[0-9a-f]{32,}$")
MAX_DISTINCT_FOR_FAKE = 3
ENTROPY_THRESHOLD = 4.2
MIN_SECRET_LITERAL_LENGTH = 12


def shannon_entropy(value: str) -> float:
    counts = Counter(value)
    length = len(value)
    return -sum(
        (count / length) * math.log2(count / length) for count in counts.values()
    )


def clearly_fake(value: str) -> bool:
    lowered = value.lower()
    if any(marker in lowered for marker in CLEARLY_FAKE_MARKERS):
        return True
    if len(set(value)) <= MAX_DISTINCT_FOR_FAKE:
        return True
    return " " in value.strip()


def high_entropy(value: str) -> bool:
    if HEX_DIGEST.match(value):
        return False
    has_lower = any(character.islower() for character in value)
    has_upper = any(character.isupper() for character in value)
    has_digit = any(character.isdigit() for character in value)
    if not (has_lower and has_upper and has_digit):
        return False
    return shannon_entropy(value) >= ENTROPY_THRESHOLD


def assigned_name(node: ast.AST) -> str:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    elif isinstance(node, ast.keyword):
        return node.arg or ""
    else:
        return ""
    names = [target.id for target in targets if isinstance(target, ast.Name)]
    return names[0] if names else ""


def string_value(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def value_node_of(node: ast.AST) -> ast.AST | None:
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        return node.value
    if isinstance(node, ast.keyword):
        return node.value
    return None


def failure_for(node: ast.AST, label: str) -> str | None:
    value_node = value_node_of(node)
    if value_node is None:
        return None
    value = string_value(value_node)
    if value is None or clearly_fake(value):
        return None
    name = assigned_name(node)
    line = getattr(node, "lineno", 1)
    if SECRET_NAME.search(name) and len(value) >= MIN_SECRET_LITERAL_LENGTH:
        return (
            f"{label}:{line}: Use an obviously fake low-entropy fixture "
            f"for {name} instead of a secret-looking literal; secret "
            "scanners flag it and block the pull request."
        )
    if any(high_entropy(candidate) for candidate in TOKEN_CANDIDATE.findall(value)):
        return (
            f"{label}:{line}: Replace the high-entropy literal "
            "assigned here with an obviously fake low-entropy "
            "phrase; secret scanners flag it and block the "
            "pull request."
        )
    return None


def check_source(source: str, label: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    failures = [failure_for(node, label) for node in ast.walk(tree)]
    return [failure for failure in failures if failure is not None]


def check(root: Path) -> list[str]:
    failures: list[str] = []
    for path in python_files(root):
        if "tools/checks" in path.as_posix():
            continue
        failures.extend(
            check_source(path.read_text(encoding="utf-8"), relative_name(path, root))
        )
    return failures
