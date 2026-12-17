from pathlib import Path
from typing import Iterator


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def python_files(root: Path) -> Iterator[Path]:
    excluded = {".git", ".venv", "build", "dist", "__pycache__"}
    for path in root.rglob("*.py"):
        if not excluded.intersection(path.parts):
            yield path


def relative_name(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def read_text(root: Path, relative: str, failures: list[str]) -> str:
    path = root / relative
    if not path.exists():
        failures.append(f"{relative}:1: Create this file instead.")
        return ""
    return path.read_text(encoding="utf-8")
