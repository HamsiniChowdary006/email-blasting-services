import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from tools.checks.common import repository_root
from tools.checks.desktop_packaging import project_version

INSTALLER_NAME = re.compile(
    r"^ClaimsMailer-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-setup\.exe$"
)
CHECKSUM_LINE = re.compile(r"^(?P<hash>[0-9a-fA-F]{64})\s+\*?(?P<name>\S+)$")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checksum_for(checksums_text: str, filename: str) -> str | None:
    for line in checksums_text.splitlines():
        match = CHECKSUM_LINE.match(line.strip())
        if match and Path(match.group("name")).name == filename:
            return match.group("hash").lower()
    return None


def build_manifest(
    installer: Path, expected_version: str, checksums_text: str | None
) -> dict[str, object]:
    match = INSTALLER_NAME.match(installer.name)
    if match is None:
        raise ValueError(
            f"Name the installer ClaimsMailer-<version>-setup.exe instead of "
            f"{installer.name}."
        )
    version = match.group("version")
    if expected_version and version != expected_version:
        raise ValueError(
            f"Match the installer version to pyproject version "
            f"{expected_version} instead of {version}."
        )
    digest = sha256_of(installer)
    if checksums_text is not None:
        published = checksum_for(checksums_text, installer.name)
        if published is None:
            raise ValueError(
                f"Publish a SHA256SUMS.txt line for {installer.name} instead."
            )
        if published != digest:
            raise ValueError(
                f"Regenerate SHA256SUMS.txt for {installer.name} instead: "
                f"published {published}, built {digest}."
            )
    return {
        "download_enabled": False,
        "installer_filename": installer.name,
        "sha256": digest,
        "size_bytes": installer.stat().st_size,
        "status": "built",
        "version": version,
    }


def manifest_text(manifest: dict[str, object]) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release_manifest")
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--checksums", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=repository_root() / "site" / "release-manifest.json",
    )
    arguments = parser.parse_args(argv)
    try:
        checksums_text = (
            arguments.checksums.read_text(encoding="utf-8")
            if arguments.checksums is not None
            else None
        )
        manifest = build_manifest(
            arguments.installer,
            project_version(repository_root()),
            checksums_text,
        )
    except (OSError, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    arguments.output.write_text(manifest_text(manifest), encoding="utf-8")
    sys.stdout.write(f"Wrote {arguments.output} for {manifest['version']}.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
