import hashlib
from pathlib import Path

import pytest
from tools.site.release_manifest import build_manifest, manifest_text


def installer(tmp_path: Path) -> Path:
    path = tmp_path / "ClaimsMailer-0.1.0-setup.exe"
    path.write_bytes(b"fake installer bytes")
    return path


def test_manifest_records_checksum_size_and_stays_disabled(tmp_path: Path) -> None:
    path = installer(tmp_path)
    digest = hashlib.sha256(b"fake installer bytes").hexdigest()

    manifest = build_manifest(path, "0.1.0", f"{digest}  {path.name}\n")

    assert manifest == {
        "download_enabled": False,
        "installer_filename": "ClaimsMailer-0.1.0-setup.exe",
        "sha256": digest,
        "size_bytes": len(b"fake installer bytes"),
        "status": "built",
        "version": "0.1.0",
    }
    assert manifest_text(manifest) == manifest_text(
        dict(reversed(list(manifest.items())))
    )


def test_manifest_rejects_checksum_mismatch(tmp_path: Path) -> None:
    path = installer(tmp_path)

    with pytest.raises(ValueError, match="Regenerate SHA256SUMS"):
        build_manifest(path, "0.1.0", f"{'0' * 64}  {path.name}\n")


def test_manifest_rejects_missing_checksum_line(tmp_path: Path) -> None:
    path = installer(tmp_path)

    with pytest.raises(ValueError, match="Publish a SHA256SUMS"):
        build_manifest(path, "0.1.0", "")


def test_manifest_rejects_version_mismatch(tmp_path: Path) -> None:
    path = installer(tmp_path)

    with pytest.raises(ValueError, match="pyproject version 0.2.0"):
        build_manifest(path, "0.2.0", None)


def test_manifest_rejects_unexpected_installer_name(tmp_path: Path) -> None:
    path = tmp_path / "setup.exe"
    path.write_bytes(b"x")

    with pytest.raises(ValueError, match="ClaimsMailer-<version>-setup.exe"):
        build_manifest(path, "0.1.0", None)
