from collections.abc import Iterable, Iterator
from pathlib import Path

from fastapi import FastAPI
from fastapi.routing import APIRoute
from tests.fakes.web_env import make_web_env

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSRF_ALLOWLIST = frozenset({"/unsubscribe/{token}"})
AUTH_ALLOWLIST = frozenset(
    {
        "/login",
        "/login/verify",
        "/admin/login",
        "/unsubscribe/{token}",
        "/healthz",
        "/setup",
        "/setup/signup",
        "/setup/login",
        "/setup/verify",
        "/setup/check",
        "/setup/identity-check",
        "/setup/verification-status",
        "/setup/document",
        "/setup/continue",
        "/setup/sign-out",
    }
)
AUTH_MARKERS = frozenset({"require_client", "require_admin"})


def dependency_names(route: APIRoute) -> set[str]:
    names: set[str] = set()
    for dependency in route.dependencies:
        names.add(getattr(dependency.dependency, "__name__", ""))
    return names


def api_routes(routes: Iterable[object]) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from api_routes(getattr(included, "routes", ()))


def route_violations(app: FastAPI) -> list[str]:
    violations: list[str] = []
    for route in api_routes(app.routes):
        violations.extend(route_violation(route))
    return violations


def route_violation(route: APIRoute) -> list[str]:
    methods = route.methods or set()
    names = dependency_names(route)
    violations: list[str] = []
    if (
        methods & STATE_CHANGING_METHODS
        and route.path not in CSRF_ALLOWLIST
        and "require_csrf" not in names
    ):
        violations.append(f"{route.path} is missing CSRF protection")
    if route.path not in AUTH_ALLOWLIST and not (names & AUTH_MARKERS):
        violations.append(f"{route.path} is missing authentication")
    return violations


def api_route(app: FastAPI, path: str, method: str) -> APIRoute:
    for route in api_routes(app.routes):
        if route.path == path and method in (route.methods or set()):
            return route
    raise AssertionError(f"No {method} route for {path}")


def test_every_state_changing_route_has_csrf_and_auth(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        violations = route_violations(env.app)
    finally:
        env.database.close()

    assert violations == []


def test_login_home_and_logout_routes_carry_the_expected_markers(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path)
    try:
        home = api_route(env.app, "/", "GET")
        logout = api_route(env.app, "/logout", "POST")
        login = api_route(env.app, "/login", "POST")
        verify = api_route(env.app, "/login/verify", "POST")
        unsubscribe = api_route(env.app, "/unsubscribe/{token}", "POST")
        step2 = api_route(env.app, "/step2", "GET")
        schedule = api_route(env.app, "/schedule", "POST")
        skipped = api_route(env.app, "/campaigns/{campaign_id}/skipped.csv", "GET")
        admin_login = api_route(env.app, "/admin/login", "POST")
        admin_home = api_route(env.app, "/admin", "GET")
        suspend = api_route(env.app, "/admin/suspend", "POST")
        admin_logout = api_route(env.app, "/admin/logout", "POST")
    finally:
        env.database.close()

    assert "require_client" in dependency_names(home)
    assert {"require_client", "require_csrf"} <= dependency_names(logout)
    assert "require_csrf" in dependency_names(login)
    setup_signup = api_route(env.app, "/setup/signup", "POST")
    assert "require_csrf" in dependency_names(setup_signup)
    assert "require_csrf" in dependency_names(verify)
    assert "require_csrf" not in dependency_names(unsubscribe)
    assert "require_client" in dependency_names(step2)
    assert {"require_client", "require_csrf"} <= dependency_names(schedule)
    assert "require_client" in dependency_names(skipped)
    assert "require_csrf" in dependency_names(admin_login)
    assert "require_admin" not in dependency_names(admin_login)
    assert "require_admin" in dependency_names(admin_home)
    assert {"require_admin", "require_csrf"} <= dependency_names(suspend)
    assert {"require_admin", "require_csrf"} <= dependency_names(admin_logout)


def test_checker_flags_an_unmarked_state_changing_route() -> None:
    app = FastAPI()

    @app.post("/unsafe")
    def unsafe() -> dict[str, bool]:
        return {"ok": True}

    violations = route_violations(app)

    assert "/unsafe is missing CSRF protection" in violations
    assert "/unsafe is missing authentication" in violations


def test_checker_flags_an_unmarked_read_route() -> None:
    app = FastAPI()

    @app.get("/private")
    def private() -> dict[str, bool]:
        return {"ok": True}

    violations = route_violations(app)

    assert violations == ["/private is missing authentication"]
