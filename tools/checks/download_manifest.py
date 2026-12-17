import json
import re
from pathlib import Path

from tools.checks.common import read_text
from tools.checks.desktop_packaging import project_version
from tools.site.release_manifest import checksum_for, sha256_of

MANIFEST_RELATIVE = "site/release-manifest.json"
SHA256_VALUE = re.compile(r"^[0-9a-f]{64}$")


def load_manifest(root: Path, failures: list[str]) -> dict[str, object]:
    source = read_text(root, MANIFEST_RELATIVE, failures)
    if not source:
        return {}
    try:
        parsed: object = json.loads(source)
    except json.JSONDecodeError:
        failures.append(f"{MANIFEST_RELATIVE}:1: Keep the manifest valid JSON instead.")
        return {}
    if not isinstance(parsed, dict):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Keep the manifest a JSON object instead."
        )
        return {}
    return {str(key): value for key, value in parsed.items()}


def check_manifest_shape(root: Path, manifest: dict[str, object]) -> list[str]:
    failures: list[str] = []
    version = manifest.get("version")
    filename = manifest.get("installer_filename")
    expected_version = project_version(root)
    if expected_version and version != expected_version:
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Match the manifest version to pyproject "
            f"version {expected_version} instead."
        )
    if filename != f"ClaimsMailer-{version}-setup.exe":
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Name the installer "
            f"ClaimsMailer-{version}-setup.exe instead."
        )
    failures.extend(check_manifest_checksum(manifest))
    return failures


def check_manifest_checksum(manifest: dict[str, object]) -> list[str]:
    failures: list[str] = []
    sha256 = manifest.get("sha256")
    size = manifest.get("size_bytes")
    if sha256 is not None and not (
        isinstance(sha256, str) and SHA256_VALUE.match(sha256)
    ):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Publish a lowercase SHA-256 checksum or "
            "null instead."
        )
    if size is not None and not (isinstance(size, int) and size > 0):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Publish a positive installer size or null instead."
        )
    failures.extend(check_manifest_status(manifest, sha256, size))
    return failures


def check_manifest_status(
    manifest: dict[str, object], sha256: object, size: object
) -> list[str]:
    failures: list[str] = []
    if manifest.get("status") == "built" and (sha256 is None or size is None):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Regenerate the manifest from the built "
            "installer instead of marking it built without a checksum."
        )
    if manifest.get("status") == "not-yet-built" and (
        sha256 is not None or size is not None
    ):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Mark a manifest with a checksum as built instead."
        )
    if manifest.get("status") not in ("built", "not-yet-built"):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Mark the manifest built or not-yet-built instead."
        )
    return failures


def check_manifest_artifacts(root: Path, manifest: dict[str, object]) -> list[str]:
    failures: list[str] = []
    filename = manifest.get("installer_filename")
    if not isinstance(filename, str):
        return failures
    installer = root / "dist" / "installer" / filename
    if installer.exists():
        if manifest.get("sha256") != sha256_of(installer):
            failures.append(
                f"{MANIFEST_RELATIVE}:1: Regenerate the manifest instead: its "
                f"SHA-256 does not match dist/installer/{filename}."
            )
        if manifest.get("size_bytes") != installer.stat().st_size:
            failures.append(
                f"{MANIFEST_RELATIVE}:1: Regenerate the manifest instead: its "
                f"size does not match dist/installer/{filename}."
            )
    checksums = root / "dist" / "installer" / "SHA256SUMS.txt"
    if checksums.exists():
        published = checksum_for(checksums.read_text(encoding="utf-8"), filename)
        if published is None or published != manifest.get("sha256"):
            failures.append(
                f"{MANIFEST_RELATIVE}:1: Regenerate the manifest from "
                "SHA256SUMS.txt instead: the checksums disagree."
            )
    return failures


def check_manifest(
    root: Path, manifest: dict[str, object], gate_is_open: bool
) -> list[str]:
    failures = check_manifest_shape(root, manifest)
    failures.extend(check_manifest_artifacts(root, manifest))
    if gate_is_open and (
        manifest.get("download_enabled") is not True
        or manifest.get("sha256") is None
        or manifest.get("size_bytes") is None
    ):
        failures.append(
            f"{MANIFEST_RELATIVE}:1: Publish the built manifest with its "
            "checksum before opening the download gate instead."
        )
    return failures
