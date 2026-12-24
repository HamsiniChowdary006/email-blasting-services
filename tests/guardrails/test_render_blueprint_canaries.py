from pathlib import Path

from tools.checks import render_blueprint
from tools.checks.run import CHECKS

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def blueprint_root(tmp_path: Path, blueprint: str) -> Path:
    (tmp_path / "render.yaml").write_text(blueprint, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<html></html>\n", encoding="utf-8")
    web = tmp_path / "src" / "service" / "web"
    web.mkdir(parents=True)
    (web / "app.py").write_text('route = "/healthz"\n', encoding="utf-8")
    return tmp_path


def real_blueprint() -> str:
    return (REPOSITORY_ROOT / "render.yaml").read_text(encoding="utf-8")


def test_committed_blueprint_passes_the_render_check(tmp_path: Path) -> None:
    assert render_blueprint.check(blueprint_root(tmp_path, real_blueprint())) == []


def test_committed_secret_value_fails_the_render_check(tmp_path: Path) -> None:
    blueprint = real_blueprint().replace(
        "      - key: SERVICE_ADMIN_TOKEN\n        sync: false",
        "      - key: SERVICE_ADMIN_TOKEN\n        value: committed-canary-value",
    )
    failures = render_blueprint.check(blueprint_root(tmp_path, blueprint))
    assert any("Never commit a value for SERVICE_ADMIN_TOKEN" in f for f in failures)


def test_missing_env_var_fails_the_render_check(tmp_path: Path) -> None:
    blueprint = real_blueprint().replace(
        "      - key: SERVICE_DIDIT_WEBHOOK_SECRET\n        sync: false\n", ""
    )
    failures = render_blueprint.check(blueprint_root(tmp_path, blueprint))
    assert any("SERVICE_DIDIT_WEBHOOK_SECRET" in f for f in failures)


def test_unknown_env_var_fails_the_render_check(tmp_path: Path) -> None:
    blueprint = real_blueprint().replace(
        "      - key: SERVICE_DIDIT_WEBHOOK_SECRET",
        "      - key: SERVICE_DIDIT_WEBHOOK_SECRETS\n        sync: false\n"
        "      - key: SERVICE_DIDIT_WEBHOOK_SECRET",
    )
    failures = render_blueprint.check(blueprint_root(tmp_path, blueprint))
    assert any("unknown env var SERVICE_DIDIT_WEBHOOK_SECRETS" in f for f in failures)


def test_wrong_region_plan_and_health_path_fail_the_render_check(
    tmp_path: Path,
) -> None:
    blueprint = (
        real_blueprint()
        .replace("region: singapore", "region: oregon")
        .replace("plan: free", "plan: starter")
        .replace("healthCheckPath: /healthz", "healthCheckPath: /")
    )
    failures = render_blueprint.check(blueprint_root(tmp_path, blueprint))
    assert any("region" in f for f in failures)
    assert any("plan" in f for f in failures)
    assert any("healthCheckPath" in f for f in failures)


def test_unconfirmed_custom_domains_fail_the_render_check(tmp_path: Path) -> None:
    blueprint = real_blueprint().replace(
        "    healthCheckPath: /healthz\n",
        "    healthCheckPath: /healthz\n    domains:\n      - accounts.example.com\n",
    )
    failures = render_blueprint.check(blueprint_root(tmp_path, blueprint))
    assert any("custom domains" in f for f in failures)


def test_render_blueprint_check_is_registered() -> None:
    assert render_blueprint.check in CHECKS
