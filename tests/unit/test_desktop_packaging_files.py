import ast
from pathlib import Path

from tools.checks import desktop_packaging

ROOT = Path(__file__).resolve().parents[2]


def test_packaging_files_satisfy_desktop_check() -> None:
    assert desktop_packaging.check(ROOT) == []


def test_pyinstaller_spec_parses_and_bundles_resource_directories() -> None:
    source = (ROOT / "packaging" / "claims-mailer.spec").read_text(encoding="utf-8")
    ast.parse(source)

    for destination, source_directory in desktop_packaging.REQUIRED_DATAS:
        assert destination in source
        assert (ROOT / source_directory).is_dir()
        assert any((ROOT / source_directory).iterdir())


def test_pyinstaller_is_pinned_as_build_only_dependency() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    allowed = (ROOT / "ALLOWED_DEPS.txt").read_text(encoding="utf-8")

    assert pyproject.count("pyinstaller==6.21.0") == 1
    assert "build:\npyinstaller==6.21.0" in allowed
    runtime_section = pyproject.split("[project.optional-dependencies]")[0]
    assert "pyinstaller" not in runtime_section
