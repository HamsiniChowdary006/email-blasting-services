import ast
import re
from pathlib import Path

from tools.checks.common import python_files, relative_name

TASK_MARKER = re.compile(r"\b(?:" + "TO" + "DO|FIX" + "ME" + r")\b")
MAX_FILE_LINES = 399
MAX_COMPLEXITY = 9
MAX_PARAMETERS = 5
DECISION_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.IfExp,
    ast.comprehension,
)


def function_complexity(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    complexity = 1
    pending: list[ast.AST] = [node]
    while pending:
        current = pending.pop()
        if current is not node and isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            continue
        if isinstance(current, DECISION_NODES):
            complexity += 1
        if isinstance(current, ast.BoolOp):
            complexity += len(current.values) - 1
        pending.extend(ast.iter_child_nodes(current))
    return complexity


def function_parameter_count(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> int:
    arguments = node.args
    return (
        len(arguments.posonlyargs)
        + len(arguments.args)
        + len(arguments.kwonlyargs)
        + int(arguments.vararg is not None)
        + int(arguments.kwarg is not None)
    )


def inspect_source(path: Path, root: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    filename = relative_name(path, root)
    lines = source.splitlines()
    return inspect_lines(filename, lines) + inspect_ast(filename, ast.parse(source))


def inspect_lines(filename: str, lines: list[str]) -> list[str]:
    failures: list[str] = []
    if len(lines) > MAX_FILE_LINES:
        failures.append(
            f"{filename}:400: Keep each file below 400 lines by splitting it instead."
        )
    for line_number, line in enumerate(lines, start=1):
        if TASK_MARKER.search(line):
            failures.append(
                f"{filename}:{line_number}: Remove unfinished work markers and "
                "finish the implementation instead."
            )
    return failures


def inspect_ast(filename: str, module: ast.Module) -> list[str]:
    failures: list[str] = []
    for node in ast.walk(module):
        if isinstance(node, ast.Name) and node.id == "Any":
            failures.append(
                f"{filename}:{node.lineno}: Replace Any with a precise type instead."
            )
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if function_complexity(node) > MAX_COMPLEXITY:
                failures.append(
                    f"{filename}:{node.lineno}: Split this function to reduce "
                    "cyclomatic complexity below 10 instead."
                )
            if function_parameter_count(node) > MAX_PARAMETERS:
                failures.append(
                    f"{filename}:{node.lineno}: Reduce this function to five "
                    "parameters or fewer instead."
                )
    return failures


def check(root: Path) -> list[str]:
    return [
        failure for path in python_files(root) for failure in inspect_source(path, root)
    ]
