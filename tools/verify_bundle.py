import argparse
import hashlib
import re
import sys
from pathlib import Path

FORBIDDEN_SUFFIXES = frozenset(
    {
        ".py",
        ".pyc",
        ".pyo",
        ".pyi",
        ".map",
        ".pdb",
        ".spec",
        ".db",
        ".dpapi",
        ".pem",
        ".key",
        ".p12",
    }
)
FORBIDDEN_NAMES = frozenset({"__pycache__", ".env", "secrets.json"})
READ_CHUNK_BYTES = 1024 * 1024
SCAN_OVERLAP_BYTES = 4096
SECRET_PATTERNS = (
    re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"\bghp_[A-Za-z0-9]{36,}\b"),
    re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(
        rb"(?i)(?:aws_secret_access_key|service_app_secret|service_admin_token"
        rb'|didit_webhook_secret)\s*[:=]\s*[^\s"\']{16,}'
    ),
)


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
        problems.extend(path_problems(bundle, path))
    return problems


def path_problems(bundle: Path, path: Path) -> list[str]:
    relative = path.relative_to(bundle).as_posix()
    problems: list[str] = []
    if path.is_symlink():
        problems.append(f"{relative}: symlink must not ship in the bundle")
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        problems.append(
            f"{relative}: source, map or debug file must not ship in the bundle"
        )
    parts = path.relative_to(bundle).parts
    if any(part in FORBIDDEN_NAMES for part in parts) or any(
        part.startswith(".env.") for part in parts
    ):
        problems.append(f"{relative}: cache, env or secret file must not ship")
    if not path.is_symlink() and contains_secret_pattern(path):
        problems.append(f"{relative}: secret pattern must not ship in the bundle")
    return problems


def contains_secret_pattern(path: Path) -> bool:
    tail = b""
    with path.open("rb") as handle:
        while chunk := handle.read(READ_CHUNK_BYTES):
            window = tail + chunk
            if any(pattern.search(window) for pattern in SECRET_PATTERNS):
                return True
            tail = window[-SCAN_OVERLAP_BYTES:]
    return False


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
