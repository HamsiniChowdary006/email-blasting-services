import hashlib
import json
import shutil
from pathlib import Path

from tools.checks import download_site
from tools.checks.common import repository_root


def copied_site(tmp_path: Path) -> Path:
    root = repository_root()
    shutil.copytree(root / "site", tmp_path / "site")
    (tmp_path / "docs").mkdir()
    shutil.copy(root / "docs" / "RELEASE_CHECKLIST.md", tmp_path / "docs")
    shutil.copy(root / "pyproject.toml", tmp_path)
    return tmp_path


def write_manifest(root: Path, sha256: str, size: int) -> None:
    manifest = {
        "download_enabled": False,
        "installer_filename": "ClaimsMailer-0.1.0-setup.exe",
        "sha256": sha256,
        "size_bytes": size,
        "status": "built",
        "version": "0.1.0",
    }
    (root / "site" / "release-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def built_installer(root: Path) -> bytes:
    payload = b"fake installer bytes"
    installer = root / "dist" / "installer" / "ClaimsMailer-0.1.0-setup.exe"
    installer.parent.mkdir(parents=True)
    installer.write_bytes(payload)
    return payload


def test_download_site_accepts_the_committed_site(tmp_path: Path) -> None:
    assert download_site.check(copied_site(tmp_path)) == []


def test_manifest_checksum_mismatch_with_installer_fails(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    payload = built_installer(root)
    write_manifest(root, "0" * 64, len(payload))

    failures = download_site.check(root)

    assert any("SHA-256 does not match" in failure for failure in failures)


def test_manifest_checksum_mismatch_with_sha256sums_fails(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    payload = built_installer(root)
    digest = hashlib.sha256(payload).hexdigest()
    write_manifest(root, digest, len(payload))
    (root / "dist" / "installer" / "SHA256SUMS.txt").write_text(
        f"{'0' * 64}  ClaimsMailer-0.1.0-setup.exe\n", encoding="utf-8"
    )

    failures = download_site.check(root)

    assert any("checksums disagree" in failure for failure in failures)


def test_installer_link_stays_disabled_until_launch_gate(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    index = root / "site" / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8")
        + '<a href="ClaimsMailer-0.1.0-setup.exe">Download</a>\n',
        encoding="utf-8",
    )

    failures = download_site.check(root)

    assert any("launch gate" in failure for failure in failures)


def test_enabling_download_before_repo_private_fails(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    config = root / "site" / "assets" / "config.js"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "downloadEnabled: false", "downloadEnabled: true"
        ),
        encoding="utf-8",
    )

    failures = download_site.check(root)

    assert any("Flip the repository private" in failure for failure in failures)


def test_support_email_must_be_the_help_mailbox(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    config = root / "site" / "assets" / "config.js"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "help@agentsforyou.co", "support@agentsforyou.co"
        ),
        encoding="utf-8",
    )

    failures = download_site.check(root)

    assert any("help@agentsforyou.co" in failure for failure in failures)


def test_placeholder_domain_outside_config_fails(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    support = root / "site" / "support.html"
    support.write_text(
        support.read_text(encoding="utf-8") + "<p>PLACEHOLDER-DOMAIN.example</p>\n",
        encoding="utf-8",
    )

    failures = download_site.check(root)

    assert any("one config constant" in failure for failure in failures)


def test_external_asset_and_broken_link_fail(tmp_path: Path) -> None:
    root = copied_site(tmp_path)
    index = root / "site" / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8")
        + '<script src="https://cdn.example.invalid/x.js"></script>\n'
        + '<a href="missing.html">Missing</a>\n',
        encoding="utf-8",
    )

    failures = download_site.check(root)

    assert any("external assets" in failure for failure in failures)
    assert any("existing site file" in failure for failure in failures)
