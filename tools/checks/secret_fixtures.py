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
    if " " in value.strip():
        return True
    if value.startswith("$argon2"):
        return True
    return len(set(value)) <= MAX_DISTINCT_FOR_FAKE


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


FAKE_MARKERS = ("test", "fake", "example", "placeholder", "canary")


def hyphenated_fake_phrase(value: str) -> bool:
    lowered = value.lower()
    return "-" in value and any(marker in lowered for marker in FAKE_MARKERS)


def dict_entry_failure(
    key: str | None, value: str | None, line: int, label: str
) -> str | None:
    if key is None or value is None or clearly_fake(value):
        return None
    if not SECRET_NAME.search(key):
        return None
    if len(value) < MIN_SECRET_LITERAL_LENGTH:
        return None
    if hyphenated_fake_phrase(value):
        return None
    return (
        f"{label}:{line}: Use an obviously fake low-entropy fixture "
        f"for {key} instead of a secret-looking literal; secret "
        "scanners flag it and block the pull request."
    )


def dict_failure(node: ast.AST, label: str) -> str | None:
    if not isinstance(node, ast.Dict):
        return None
    for key_node, value_node in zip(node.keys, node.values, strict=True):
        if key_node is None:
            continue
        failure = dict_entry_failure(
            string_value(key_node),
            string_value(value_node),
            getattr(value_node, "lineno", 1),
            label,
        )
        if failure is not None:
            return failure
    return None


def constant_failure(node: ast.AST, label: str) -> str | None:
    value = string_value(node)
    if value is None or clearly_fake(value):
        return None
    if any(high_entropy(candidate) for candidate in TOKEN_CANDIDATE.findall(value)):
        line = getattr(node, "lineno", 1)
        return (
            f"{label}:{line}: Replace the high-entropy literal "
            "here with an obviously fake low-entropy phrase; secret "
            "scanners flag it and block the pull request."
        )
    return None


def check_source(source: str, label: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    failures: list[str] = []
    seen_lines: set[int] = set()
    for node in ast.walk(tree):
        failure = (
            failure_for(node, label)
            or dict_failure(node, label)
            or constant_failure(node, label)
        )
        if failure is None:
            continue
        line = getattr(node, "lineno", 1)
        if line in seen_lines:
            continue
        seen_lines.add(line)
        failures.append(failure)
    return failures


def check(root: Path) -> list[str]:
    failures: list[str] = []
    for path in python_files(root):
        if "tools/checks" in path.as_posix():
            continue
        failures.extend(
            check_source(path.read_text(encoding="utf-8"), relative_name(path, root))
        )
    return failures
