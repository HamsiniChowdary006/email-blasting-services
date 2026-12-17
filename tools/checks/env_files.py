import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from mailer.config import settings_environment_fields
from service.config import service_environment_fields

REQUIRED_GITIGNORE_PATTERNS = (
    ".env",
    ".env.*",
    "!.env.example",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    "data/",
    "backups/",
    "artifacts/",
    "__pycache__/",
    ".venv/",
    ".mypy_cache/",
    ".ruff_cache/",
    ".pytest_cache/",
    ".hypothesis/",
    ".mutmut-cache/",
)
ENV_ASSIGNMENT = re.compile(r"^\s*(#\s*)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


@dataclass(frozen=True)
class EnvExampleEntry:
    value: str
    commented: bool
    line_number: int


@dataclass(frozen=True)
class TrackedPaths:
    paths: tuple[str, ...]
    outside_repository: bool
    command_failed: bool


def check(root: Path) -> list[str]:
    return (
        check_gitignore(root) + check_tracked_env_files(root) + check_env_example(root)
    )


def check_gitignore(root: Path) -> list[str]:
    path = root / ".gitignore"
    if not path.exists():
        return [
            f".gitignore:1: Create .gitignore and add the required pattern "
            f"{pattern!r} instead."
            for pattern in REQUIRED_GITIGNORE_PATTERNS
        ]
    configured = set(path.read_text(encoding="utf-8").splitlines())
    return [
        f".gitignore:1: Add the missing ignore pattern {pattern!r} instead."
        for pattern in REQUIRED_GITIGNORE_PATTERNS
        if pattern not in configured
    ]


def git_tracked_paths(root: Path) -> TrackedPaths:
    repository = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=False,
        text=True,
    )
    if repository.returncode != 0:
        return TrackedPaths((), outside_repository=True, command_failed=False)
    tracked = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        check=False,
    )
    if tracked.returncode != 0:
        return TrackedPaths((), outside_repository=False, command_failed=True)
    return TrackedPaths(
        tuple(
            path.decode("utf-8", errors="surrogateescape")
            for path in tracked.stdout.split(b"\0")
            if path
        ),
        outside_repository=False,
        command_failed=False,
    )


def check_tracked_env_files(root: Path) -> list[str]:
    tracked = git_tracked_paths(root)
    if tracked.outside_repository:
        return []
    if tracked.command_failed:
        return [
            "tools/checks/env_files.py:1: Run git ls-files successfully to inspect "
            "tracked environment files instead."
        ]
    return tracked_env_file_failures(tracked.paths)


def tracked_env_file_failures(paths: tuple[str, ...]) -> list[str]:
    return [
        f"{path}:1: Untrack this environment file with git rm --cached instead."
        for path in paths
        if is_env_file(path)
    ]


def is_env_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return name == ".env" or (name.startswith(".env.") and name != ".env.example")


def check_env_example(root: Path) -> list[str]:
    path = root / ".env.example"
    if not path.exists():
        return [
            ".env.example:1: Create a template with every Settings variable instead."
        ]
    entries, duplicates = parse_env_example(path)
    expected = {
        **dict(settings_environment_fields()),
        **dict(service_environment_fields()),
    }
    return env_example_name_failures(
        entries, duplicates, expected
    ) + env_entry_failures(entries, expected)


def env_example_name_failures(
    entries: dict[str, EnvExampleEntry],
    duplicates: set[str],
    expected: dict[str, bool],
) -> list[str]:
    actual = set(entries)
    if actual == set(expected) and not duplicates:
        return []
    missing = sorted(set(expected) - actual)
    unexpected = sorted(actual - set(expected))
    return [
        ".env.example:1: Match .env.example names to Settings fields instead. "
        f"Missing: {', '.join(missing) or 'none'}; "
        f"unexpected: {', '.join(unexpected) or 'none'}; "
        f"duplicates: {', '.join(sorted(duplicates)) or 'none'}."
    ]


def env_entry_failures(
    entries: dict[str, EnvExampleEntry],
    expected: dict[str, bool],
) -> list[str]:
    failures: list[str] = []
    for name, entry in entries.items():
        if name not in expected:
            continue
        failure = validate_env_entry(name, entry, expected[name])
        if failure:
            failures.append(failure)
    return failures


def parse_env_example(path: Path) -> tuple[dict[str, EnvExampleEntry], set[str]]:
    entries: dict[str, EnvExampleEntry] = {}
    duplicates: set[str] = set()
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        match = ENV_ASSIGNMENT.fullmatch(line)
        if match is None:
            continue
        name = match.group(2)
        if name in entries:
            duplicates.add(name)
        entries[name] = EnvExampleEntry(
            value=match.group(3).strip(),
            commented=match.group(1) is not None,
            line_number=line_number,
        )
    return entries, duplicates


def validate_env_entry(
    name: str,
    entry: EnvExampleEntry,
    required: bool,
) -> str:
    if not entry.value:
        return (
            f".env.example:{entry.line_number}: Set a non-empty placeholder or "
            f"default for {name} "
            "instead."
        )
    if required and entry.commented:
        return (
            f".env.example:{entry.line_number}: Keep required variable {name} "
            "uncommented instead."
        )
    if not required and not entry.commented:
        return (
            f".env.example:{entry.line_number}: Comment out optional variable "
            f"{name} instead."
        )
    return ""
