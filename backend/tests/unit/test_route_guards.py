"""Every API and gateway route has an auth guard or an allowlist entry (E14.S6 R-55).

See ``tests/route_guards.py`` for what counts as a guard and the allowlists. The API's
handler-checked routes are called for real in ``tests/db/test_route_guards_db.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from pathcreators.app import create_app
from pathcreators.gateway.app import create_app as create_gateway_app
from pathcreators.security.auth.dependencies import (
    CurrentUser,
    OptionalUser,
    csrf_protect,
    require_user,
)
from tests.route_guards import (
    API_ALLOWLIST,
    GATEWAY_ALLOWLIST,
    UNSAFE,
    Exempt,
    Kind,
    audit,
    served_routes,
)


@pytest.fixture(scope="module")
def api() -> FastAPI:
    return create_app()


@pytest.fixture(scope="module")
def gateway() -> FastAPI:
    return create_gateway_app()


def test_every_api_route_has_a_guard_or_an_allowlist_entry(api: FastAPI) -> None:
    assert audit(api, API_ALLOWLIST) == []


def test_every_gateway_route_has_an_allowlist_entry(gateway: FastAPI) -> None:
    assert audit(gateway, GATEWAY_ALLOWLIST) == []


def test_the_audit_sees_the_whole_api(api: FastAPI) -> None:
    """Including the routers nested inside ``api/events`` (``_access``, ``_window``), so a
    change in how FastAPI keeps included routers can't make the audit pass vacuously."""
    served = {(r.method, r.path) for r in served_routes(api)}
    assert len(served) > 140
    assert ("POST", "/api/events/{event_id}/window/close") in served  # _window
    assert ("POST", "/api/events/{event_id}/teams/{team_id}/suspend") in served  # _access
    assert ("PUT", "/api/console-actions/teams/{team_id}/quota") in served  # E12.S2


def test_every_cookie_route_that_changes_state_checks_csrf(api: FastAPI) -> None:
    for route in served_routes(api):
        if route.method in UNSAFE and "session" in route.guards:
            assert "csrf" in route.guards, route


# --- the audit catches what it should -----------------------------------------------------


def _with(app: FastAPI, router: APIRouter) -> FastAPI:
    app.include_router(router)
    return app


def test_a_new_unguarded_route_fails_the_audit() -> None:
    router = APIRouter(prefix="/api/r55-probe")

    @router.get("/open")
    async def open_read() -> dict[str, str]:
        return {}

    @router.post("/maybe")
    async def optional_user_only(user: OptionalUser) -> dict[str, str]:  # not a guard
        return {}

    @router.post("/guarded")
    async def guarded(user: CurrentUser) -> dict[str, str]:
        return {}

    problems = audit(_with(create_app(), router), API_ALLOWLIST)
    assert problems == [
        "no auth guard: GET /api/r55-probe/open (use CurrentUser / require_role /"
        " require_event_role / builder_session, or add it to the allowlist with a reason)",
        "no auth guard: POST /api/r55-probe/maybe (use CurrentUser / require_role /"
        " require_event_role / builder_session, or add it to the allowlist with a reason)",
    ]


def test_an_unguarded_route_in_a_nested_router_fails_the_audit() -> None:
    inner = APIRouter(prefix="/inner")

    @inner.delete("/thing")
    async def delete_thing() -> None:
        return None

    outer = APIRouter(prefix="/api/r55-nested")
    outer.include_router(inner)
    problems = audit(_with(create_app(), outer), API_ALLOWLIST)
    assert len(problems) == 1
    assert problems[0].startswith("no auth guard: DELETE /api/r55-nested/inner/thing")


def test_a_router_level_guard_counts() -> None:
    router = APIRouter(prefix="/api/r55-router", dependencies=[Depends(require_user)])

    @router.post("/x")
    async def guarded_by_the_router() -> None:
        return None

    app = _with(create_app(), router)
    assert audit(app, API_ALLOWLIST) == []
    assert any(r.path == "/api/r55-router/x" for r in served_routes(app))


def test_allowlist_problems_are_reported() -> None:
    router = APIRouter(prefix="/api/r55-forms")

    @router.post("/form")  # allowlisted as a CSRF form, but has no csrf_protect
    async def form() -> None:
        return None

    @router.post("/public")  # allowlisted as public, unsafe, with no reason for no CSRF
    async def public_write() -> None:
        return None

    @router.post("/form-ok")
    async def form_ok(_: Annotated[None, Depends(csrf_protect)]) -> None:
        return None

    allowlist = {
        **API_ALLOWLIST,
        ("POST", "/api/r55-forms/form"): Exempt(Kind.CSRF_FORM, "probe"),
        ("POST", "/api/r55-forms/public"): Exempt(Kind.PUBLIC, "probe"),
        ("POST", "/api/r55-forms/form-ok"): Exempt(Kind.CSRF_FORM, "probe"),
        ("GET", "/api/gone"): Exempt(Kind.PUBLIC, "a route that was removed"),
        ("GET", "/api/auth/me"): Exempt(Kind.PUBLIC, "guarded, so this entry is stale"),
    }
    problems = audit(_with(create_app(), router), allowlist)
    assert sorted(problems) == sorted(
        [
            "anonymous form without csrf_protect: POST /api/r55-forms/form",
            "unsafe method without CSRF, and no reason given: POST /api/r55-forms/public",
            "stale allowlist entry, no such route: GET /api/gone",
            "stale allowlist entry, the route has a guard now: GET /api/auth/me",
        ]
    )


def test_a_new_gateway_route_fails_the_audit() -> None:
    app = create_gateway_app()

    @app.get("/v1/models")
    async def models() -> dict[str, str]:
        return {}

    assert audit(app, GATEWAY_ALLOWLIST) == [
        "no auth guard: GET /v1/models (use CurrentUser / require_role / require_event_role /"
        " builder_session, or add it to the allowlist with a reason)"
    ]


# --- the gateway's handler-checked routes refuse without a valid builder token ------------

FORGED = "pcb_" + "forged" * 8
GATEWAY_CHECKED = sorted(k for k, v in GATEWAY_ALLOWLIST.items() if v.kind is Kind.IN_HANDLER)


@pytest.fixture(scope="module")
def gateway_client() -> Iterator[TestClient]:
    with TestClient(create_gateway_app()) as client:
        yield client


@pytest.mark.parametrize(("method", "path"), GATEWAY_CHECKED)
@pytest.mark.parametrize(
    "credential",
    [{}, {"authorization": f"Bearer {FORGED}"}, {"x-api-key": FORGED}],
    ids=["none", "forged-bearer", "forged-api-key"],
)
def test_gateway_routes_refuse_without_a_builder_token(
    gateway_client: TestClient, method: str, path: str, credential: dict[str, str]
) -> None:
    headers = {"accept": "application/json, text/event-stream", **credential}
    response = gateway_client.request(method, path, headers=headers, json={})
    assert response.status_code == 401, response.text[:200]
