import re
from pathlib import Path

ENVIRONMENT_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
QUOTED_VALUE_MIN_LENGTH = 2


def read_dotenv(path: Path) -> tuple[dict[str, str], list[str]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}, [".env: Could not read the opted-in dotenv file."]
    values: dict[str, str] = {}
    issues: list[str] = []
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if not valid_dotenv_assignment(line):
            issues.append(
                f".env:{line_number}: Use a KEY=VALUE line with a valid variable name."
            )
            continue
        key, raw_value = line.split("=", maxsplit=1)
        name = key.strip()
        if name in values:
            issues.append(f"{name}: Define each dotenv variable only once.")
        value = parse_dotenv_value(raw_value.strip())
        if value is None:
            issues.append(f"{name}: Close the quoted dotenv value correctly.")
            continue
        values[name] = value
    return values, issues


def valid_dotenv_assignment(line: str) -> bool:
    if "=" not in line:
        return False
    name = line.split("=", maxsplit=1)[0].strip()
    return ENVIRONMENT_NAME_PATTERN.fullmatch(name) is not None


def parse_dotenv_value(raw_value: str) -> str | None:
    if not raw_value.startswith(("'", '"')):
        return raw_value
    quote = raw_value[0]
    if len(raw_value) < QUOTED_VALUE_MIN_LENGTH or raw_value[-1] != quote:
        return None
    return raw_value[1:-1]
