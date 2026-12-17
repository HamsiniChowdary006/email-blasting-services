import sys
from pathlib import Path

import pytest

from mailer.resources import (
    migrations_directory,
    resource_path,
    static_directory,
    templates_directory,
)

RESOURCE_DIRECTORIES = (
    (templates_directory, Path("mailer/web/templates"), "login.html"),
    (static_directory, Path("mailer/web/static"), "app.css"),
    (migrations_directory, Path("mailer/infra/db/migrations"), "0001_initial.sql"),
)


def test_resources_resolve_from_source_tree() -> None:
    for resolve, _relative, marker in RESOURCE_DIRECTORIES:
        assert (resolve() / marker).is_file()


def test_resources_resolve_from_simulated_bundle_layout(tmp_path: Path) -> None:
    for _resolve, relative, marker in RESOURCE_DIRECTORIES:
        bundled = tmp_path / relative
        bundled.mkdir(parents=True)
        (bundled / marker).write_text("bundled", encoding="utf-8")

    for resolve, relative, marker in RESOURCE_DIRECTORIES:
        resolved = resolve(frozen_root=tmp_path)
        assert resolved == tmp_path / relative
        assert (resolved / marker).read_text(encoding="utf-8") == "bundled"


def test_resource_path_uses_meipass_when_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    assert resource_path("web", "templates") == tmp_path / "mailer/web/templates"
    assert templates_directory() == tmp_path / "mailer/web/templates"
