import re
import tomllib
from pathlib import Path

DEPENDENCY = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)")


def dependency_names(dependencies: list[str]) -> set[str]:
    pinned: set[str] = set()
    for dependency in dependencies:
        match = DEPENDENCY.fullmatch(dependency)
        if match:
            name = match.group(1).lower().replace("_", "-")
            pinned.add(f"{name}=={match.group(2)}")
    return pinned


def check(root: Path) -> list[str]:
    pyproject = root / "pyproject.toml"
    allowed_file = root / "ALLOWED_DEPS.txt"
    if not pyproject.exists() or not allowed_file.exists():
        return [
            f"{pyproject.name}:1: Keep pyproject.toml and ALLOWED_DEPS.txt in sync "
            "using exact pinned versions instead."
        ]
    configuration = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = configuration.get("project", {})
    required = list(project.get("dependencies", []))
    optional = project.get("optional-dependencies", {})
    development = [
        dependency for group in optional.values() for dependency in list(group)
    ]
    configured = dependency_names(required + development)
    allowed = {
        f"{match.group(1).lower().replace('_', '-')}=={match.group(2)}"
        for line in allowed_file.read_text(encoding="utf-8").splitlines()
        if (match := DEPENDENCY.fullmatch(line.strip()))
    }
    if configured == allowed and len(configured) == len(required) + len(development):
        return []
    return [
        "pyproject.toml:1: Match pinned project dependencies to "
        "ALLOWED_DEPS.txt instead."
    ]
