from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from pathcreators.api import discover_routers
from pathcreators.app import create_app
from pathcreators.observability.request_id import pick_request_id


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_request_id_is_generated(client: TestClient) -> None:
    response = client.get("/healthz")
    assert len(response.headers["x-request-id"]) == 32


def test_safe_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "abc-123.DEF_4"})
    assert response.headers["x-request-id"] == "abc-123.DEF_4"


@pytest.mark.parametrize("bad", ["", "a" * 129, "has space", "new\nline", "<script>"])
def test_unsafe_request_id_is_replaced(bad: str) -> None:
    assert pick_request_id(bad) != bad
    assert len(pick_request_id(bad)) == 32


def test_core_routers_are_discovered() -> None:
    modules = [name for name, _ in discover_routers()]
    assert "pathcreators.api.health" in modules
    assert modules == sorted(modules)


def test_discovery_includes_new_files_without_central_list(tmp_path: Path) -> None:
    root = tmp_path / "fakeapi"
    root.mkdir()
    (root / "__init__.py").write_text("")
    (root / "zeta.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter(prefix='/z')\n"
    )
    (root / "alpha").mkdir()
    (root / "alpha" / "__init__.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter(prefix='/a')\n"
    )
    (root / "_private.py").write_text("raise RuntimeError('must not be imported')\n")
    (root / "helpers.py").write_text("VALUE = 1\n")  # no router: ignored
    sys.path.insert(0, str(root.parent))
    importlib.invalidate_caches()
    try:
        import fakeapi  # type: ignore[import-not-found]

        found = discover_routers(fakeapi)
    finally:
        sys.path.remove(str(root.parent))
        for name in [m for m in sys.modules if m == "fakeapi" or m.startswith("fakeapi.")]:
            del sys.modules[name]
    assert [name for name, _ in found] == ["fakeapi.alpha", "fakeapi.zeta"]
    assert all(isinstance(r, APIRouter) for _, r in found)
    assert isinstance(fakeapi, types.ModuleType)
