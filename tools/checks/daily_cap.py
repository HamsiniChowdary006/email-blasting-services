import ast
from pathlib import Path

APPROVED_DAILY_CAP = 300


def check(root: Path) -> list[str]:
    return check_max_daily_cap(root) + check_settings_defaults(root)


def check_max_daily_cap(root: Path) -> list[str]:
    path = root / "src/mailer/domain/user_config.py"
    value = module_constant(path, "MAX_DAILY_CAP")
    if value == APPROVED_DAILY_CAP:
        return []
    return [
        f"src/mailer/domain/user_config.py:1: Keep MAX_DAILY_CAP at "
        f"{APPROVED_DAILY_CAP} instead of {value!r}; raising the daily cap "
        "needs an owner decision and an ADR."
    ]


def check_settings_defaults(root: Path) -> list[str]:
    path = root / "src/mailer/config.py"
    failures = []
    daily_cap = settings_default(path, "daily_cap")
    if daily_cap != APPROVED_DAILY_CAP:
        failures.append(
            f"src/mailer/config.py:1: Keep the daily_cap default at "
            f"{APPROVED_DAILY_CAP} instead of {daily_cap!r}."
        )
    ramp_caps = settings_default(path, "ramp_caps")
    if not isinstance(ramp_caps, tuple) or any(
        not isinstance(cap, int) or cap > APPROVED_DAILY_CAP for cap in ramp_caps
    ):
        failures.append(
            f"src/mailer/config.py:1: Keep every ramp_caps value at or below "
            f"{APPROVED_DAILY_CAP} instead of {ramp_caps!r}."
        )
    return failures


def module_constant(path: Path, name: str) -> object:
    if not path.exists():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return literal(node.value)
    return None


def settings_default(path: Path, field_name: str) -> object:
    if not path.exists():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            return class_field_default(node, field_name)
    return None


def class_field_default(node: ast.ClassDef, field_name: str) -> object:
    for item in node.body:
        if (
            isinstance(item, ast.AnnAssign)
            and isinstance(item.target, ast.Name)
            and item.target.id == field_name
            and item.value is not None
        ):
            return literal(item.value)
    return None


def literal(node: ast.expr) -> object:
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return None
