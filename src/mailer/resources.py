import sys
from pathlib import Path

PACKAGE_DIRECTORY = Path(__file__).parent


def bundle_root() -> Path | None:
    frozen_root = getattr(sys, "_MEIPASS", None)
    return Path(frozen_root) if isinstance(frozen_root, str) else None


def resource_path(*parts: str, frozen_root: Path | None = None) -> Path:
    root = frozen_root if frozen_root is not None else bundle_root()
    if root is not None:
        return root.joinpath("mailer", *parts)
    return PACKAGE_DIRECTORY.joinpath(*parts)


def templates_directory(frozen_root: Path | None = None) -> Path:
    return resource_path("web", "templates", frozen_root=frozen_root)


def static_directory(frozen_root: Path | None = None) -> Path:
    return resource_path("web", "static", frozen_root=frozen_root)


def migrations_directory(frozen_root: Path | None = None) -> Path:
    return resource_path("infra", "db", "migrations", frozen_root=frozen_root)
