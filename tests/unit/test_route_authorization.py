"""Every route must require authentication, and writes must require a role.

Regression tests for finding F-01: RBAC was implemented in auth/security.py
and api/deps.py but wired into routers/auth.py only, leaving 29 of 34 routes
reachable with no token - including a DELETE that destroyed session data.

These tests enumerate the live route table rather than hardcoding paths, so a
newly added unguarded route fails here instead of shipping.
"""
from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import init_service_dependencies

# Endpoints that are deliberately public.
PUBLIC_PATHS = {
    "/",
    "/health",
    "/health/ready",
    "/api/v1/auth/login",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
}

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# POST routes that are pure computation over the request body and persist
# nothing, so any authenticated operator - including a VIEWER - may call them.
# They still require authentication via the router-level dependency.
READ_ONLY_POST_PATHS = {
    "/api/v1/zone-sets/validate",  # geometry validation while drawing; takes no db session
    "/api/v1/auth/change-password",  # self-service, every authenticated user
}


@pytest.fixture
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    media_dir = tmp_path / "media"
    artifacts_dir = tmp_path / "artifacts"
    media_dir.mkdir()
    artifacts_dir.mkdir()
    init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'authz.db'}",
        media_dir=media_dir,
        artifacts_dir=artifacts_dir,
    )
    yield TestClient(create_app())


def _iter_api_routes(app: object) -> list[APIRoute]:
    """Collect APIRoutes, flattening included routers.

    Newer FastAPI wraps `include_router` results in `_IncludedRouter` rather
    than flattening them into `app.routes`, so recurse through
    `original_router` instead of assuming a flat list.
    """
    found: list[APIRoute] = []
    seen: set[int] = set()

    def walk(container: object) -> None:
        if id(container) in seen:
            return
        seen.add(id(container))
        for route in getattr(container, "routes", []) or []:
            if isinstance(route, APIRoute):
                found.append(route)
            inner = getattr(route, "original_router", None)
            if inner is not None:
                walk(inner)
            if getattr(route, "routes", None):
                walk(route)

    walk(app)
    for route in getattr(app, "routes", []) or []:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            walk(inner)
    return found


def _find_route(app: object, method: str, path: str) -> APIRoute:
    for route in _iter_api_routes(app):
        if route.path == path and method in (route.methods or set()):
            return route
    raise AssertionError(f"route not found: {method} {path}")


def _router_level_dependency_names(app: object) -> set[str]:
    """Dependency names attached via `include_router(..., dependencies=[...])`.

    Newer FastAPI keeps these on the `_IncludedRouter.include_context` rather
    than merging them into each route's `dependant`, so inspecting the route
    alone would miss a router-level auth guard.
    """
    names: set[str] = set()
    for entry in getattr(app, "routes", []) or []:
        context = getattr(entry, "include_context", None)
        for dependency in getattr(context, "dependencies", []) or []:
            call = getattr(dependency, "dependency", None)
            if call is not None:
                names.add(getattr(call, "__name__", ""))
    return names


def _auth_names_for(app: object, method: str, path: str) -> set[str]:
    """All auth-relevant dependency names guarding a route, from both levels."""
    route = _find_route(app, method, path)
    names = {
        call.__name__
        for call in (d.call for d in route.dependant.dependencies if d.call)
    }

    for entry in getattr(app, "routes", []) or []:
        inner = getattr(entry, "original_router", None)
        if inner is None:
            continue
        if not any(r is route for r in getattr(inner, "routes", []) or []):
            continue
        context = getattr(entry, "include_context", None)
        for dependency in getattr(context, "dependencies", []) or []:
            call = getattr(dependency, "dependency", None)
            if call is not None:
                names.add(getattr(call, "__name__", ""))
    return names


def _app_routes() -> list[tuple[str, str, str]]:
    """(method, path, endpoint name) for every non-public application route."""
    routes: list[tuple[str, str, str]] = []
    for route in _iter_api_routes(create_app()):
        if route.path in PUBLIC_PATHS:
            continue
        for method in sorted(route.methods or set()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            routes.append((method, route.path, route.name))
    return sorted(set(routes))


def _concrete(path: str) -> str:
    """Substitute placeholder values for path parameters."""
    return (
        path.replace("{session_id}", "00000000-0000-0000-0000-000000000000")
        .replace("{artifact_id}", "00000000-0000-0000-0000-000000000001")
        .replace("{asset_id}", "00000000-0000-0000-0000-000000000002")
        .replace("{zone_set_id}", "00000000-0000-0000-0000-000000000003")
        .replace("{version_id}", "00000000-0000-0000-0000-000000000004")
        .replace("{note_id}", "00000000-0000-0000-0000-000000000005")
        .replace("{user_id}", "00000000-0000-0000-0000-000000000006")
    )


def test_route_table_is_not_empty() -> None:
    """Guard against the enumeration silently matching nothing."""
    assert len(_app_routes()) > 20


@pytest.mark.parametrize(
    ("method", "path", "name"),
    _app_routes(),
    ids=[f"{m}:{p}" for m, p, _ in _app_routes()],
)
def test_every_route_declares_an_auth_dependency(
    method: str, path: str, name: str
) -> None:
    """Static check: the route's dependency tree must include authentication.

    Catches an unguarded route even when a handler would return 404 before
    ever evaluating authorization.
    """
    dependency_names = _auth_names_for(create_app(), method, path)
    # require_role returns a closure named role_checker.
    assert dependency_names & {"get_current_user", "role_checker"}, (
        f"{method} {path} ({name}) has no auth dependency: {sorted(dependency_names)}"
    )


@pytest.mark.parametrize(
    ("method", "path", "name"),
    _app_routes(),
    ids=[f"{m}:{p}" for m, p, _ in _app_routes()],
)
def test_every_route_rejects_an_anonymous_request(
    client: TestClient, method: str, path: str, name: str
) -> None:
    """Runtime check: no token means 401, never data and never a mutation."""
    response = client.request(method, _concrete(path), json={})
    assert response.status_code in (401, 403), (
        f"{method} {path} ({name}) returned {response.status_code} "
        "for an unauthenticated request"
    )


def test_anonymous_delete_cannot_destroy_a_session(client: TestClient) -> None:
    """The specific exploit from F-01, pinned.

    An unauthenticated DELETE previously returned 200 and permanently removed
    a real session together with its cascaded observations, zone results,
    notes, and artifact files.
    """
    response = client.delete("/api/v1/sessions/any-session-id")
    assert response.status_code in (401, 403)
    assert "DELETED" not in response.text


def test_health_endpoints_stay_public(client: TestClient) -> None:
    """Liveness and readiness must not require a token."""
    assert client.get("/health").status_code == 200
    assert client.get("/health/ready").status_code == 200


def test_login_stays_public(client: TestClient) -> None:
    """Login must be reachable without a token, but still reject bad credentials."""
    response = client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "wrong"}
    )
    assert response.status_code in (400, 401), response.status_code


def test_write_routes_require_a_privileged_role() -> None:
    """A viewer must not be able to mutate state.

    Write routes need require_role(...), not merely get_current_user, so that
    read-only accounts cannot create, modify, or delete analysis data.
    """
    app = create_app()
    unprotected: list[str] = []
    for route in _iter_api_routes(app):
        if route.path in PUBLIC_PATHS:
            continue
        methods = (route.methods or set()) & WRITE_METHODS
        if not methods:
            continue
        if route.path in READ_ONLY_POST_PATHS:
            continue
        for http_method in sorted(methods):
            if "role_checker" not in _auth_names_for(app, http_method, route.path):
                unprotected.append(f"{http_method} {route.path}")

    assert not unprotected, f"write routes without a role requirement: {unprotected}"
