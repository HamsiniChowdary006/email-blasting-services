import argparse
import hashlib
import sys
from pathlib import Path

FORBIDDEN_SUFFIXES = frozenset({".py", ".pyc", ".pyo", ".pyi", ".map", ".pdb", ".spec"})
FORBIDDEN_NAMES = frozenset({"__pycache__", ".env"})
READ_CHUNK_BYTES = 1024 * 1024


def bundle_files(bundle: Path) -> list[Path]:
    return sorted(
        (path for path in bundle.rglob("*") if path.is_file() or path.is_symlink()),
        key=lambda path: path.relative_to(bundle).as_posix(),
    )


def bundle_problems(bundle: Path) -> list[str]:
    if not bundle.is_dir():
        return [f"{bundle}: bundle directory does not exist"]
    problems: list[str] = []
    for path in bundle_files(bundle):
        relative = path.relative_to(bundle).as_posix()
        if path.is_symlink():
            problems.append(f"{relative}: symlink must not ship in the bundle")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(
                f"{relative}: source, map or debug file must not ship in the bundle"
            )
        if any(part in FORBIDDEN_NAMES for part in path.relative_to(bundle).parts):
            problems.append(f"{relative}: cache or env file must not ship")
    return problems


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(READ_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_lines(bundle: Path) -> list[str]:
    lines: list[str] = []
    for path in bundle_files(bundle):
        if path.is_symlink():
            continue
        relative = path.relative_to(bundle).as_posix()
        lines.append(f"{file_digest(path)}  {relative}  {path.stat().st_size}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reject source/debug files in a packaged bundle and "
        "write a deterministic SHA-256 manifest of its contents."
    )
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--manifest", type=Path)
    arguments = parser.parse_args(argv)
    problems = bundle_problems(arguments.bundle)
    if problems:
        for problem in problems:
            sys.stderr.write(f"{problem}\n")
        return 1
    lines = manifest_lines(arguments.bundle)
    if arguments.manifest is not None:
        arguments.manifest.parent.mkdir(parents=True, exist_ok=True)
        arguments.manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.stdout.write(f"Bundle verified: {len(lines)} files, no source or debug.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
