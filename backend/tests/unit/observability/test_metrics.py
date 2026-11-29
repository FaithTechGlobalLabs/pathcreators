"""Prometheus helpers and the HTTP metrics the dashboards and SLO alerts query."""

from __future__ import annotations

import urllib.request

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY, CollectorRegistry, generate_latest

from pathcreators.app import create_app
from pathcreators.observability import catalog, metrics
from pathcreators.observability.metrics import (
    MetricsMiddleware,
    counter,
    declare_jobs,
    gauge,
    track_job,
)


def _sample(registry: CollectorRegistry, name: str, **labels: str) -> float | None:
    value = registry.get_sample_value(name, labels)
    return value


def _app(registry: CollectorRegistry) -> FastAPI:
    app = FastAPI()
    app.add_middleware(MetricsMiddleware, component="test", registry=registry)

    @app.get("/items/{item_id}")
    async def item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    return app


def test_requests_are_counted_by_route_template_not_raw_path() -> None:
    registry = CollectorRegistry()
    client = TestClient(_app(registry))
    for item_id in ("a", "b", "c"):
        assert client.get(f"/items/{item_id}").status_code == 200
    labels = {"component": "test", "method": "GET", "route": "/items/{item_id}", "status": "200"}
    assert _sample(registry, "pathcreators_http_requests_total", **labels) == 3
    count = _sample(
        registry,
        "pathcreators_http_request_duration_seconds_count",
        component="test",
        method="GET",
        route="/items/{item_id}",
    )
    assert count == 3
    assert b'route="/items/a"' not in generate_latest(registry)


def test_unmatched_paths_share_one_label() -> None:
    registry = CollectorRegistry()
    client = TestClient(_app(registry))
    for path in ("/wp-admin", "/.env", "/x/y/z"):
        assert client.get(path).status_code == 404
    labels = {"component": "test", "method": "GET", "route": "<unmatched>", "status": "404"}
    assert _sample(registry, "pathcreators_http_requests_total", **labels) == 3


def test_an_exception_counts_as_a_500_and_still_propagates() -> None:
    registry = CollectorRegistry()
    client = TestClient(_app(registry), raise_server_exceptions=False)
    assert client.get("/boom").status_code == 500
    labels = {"component": "test", "method": "GET", "route": "/boom", "status": "500"}
    assert _sample(registry, "pathcreators_http_requests_total", **labels) == 1
    assert _sample(registry, "pathcreators_http_requests_in_flight", component="test") == 0


def test_the_api_app_records_its_requests() -> None:
    client = TestClient(create_app())
    before = (
        _sample(
            REGISTRY,
            "pathcreators_http_requests_total",
            component="api",
            method="GET",
            route="/healthz",
            status="200",
        )
        or 0
    )
    client.get("/healthz")
    after = _sample(
        REGISTRY,
        "pathcreators_http_requests_total",
        component="api",
        method="GET",
        route="/healthz",
        status="200",
    )
    assert after == before + 1


def test_helpers_are_idempotent_and_enforce_names() -> None:
    registry = CollectorRegistry()
    first = counter("pathcreators_things_total", "Things.", ("kind",), registry=registry)
    assert counter("pathcreators_things_total", "Things.", ("kind",), registry=registry) is first
    with pytest.raises(ValueError, match="defined differently"):
        counter("pathcreators_things_total", "Things.", ("other",), registry=registry)
    with pytest.raises(ValueError, match="must end in _total"):
        counter("pathcreators_things", "Things.", registry=registry)
    with pytest.raises(ValueError, match="start with"):
        gauge("things_in_flight", "Things.", registry=registry)


def test_track_job_counts_outcomes_and_durations() -> None:
    registry = CollectorRegistry()
    with track_job("create_repo", registry=registry):
        pass
    with pytest.raises(KeyError), track_job("create_repo", registry=registry):
        raise KeyError("x")
    ok = {"job_name": "create_repo", "outcome": "succeeded"}
    failed = {"job_name": "create_repo", "outcome": "failed"}
    assert _sample(registry, "pathcreators_job_runs_total", **ok) == 1
    assert _sample(registry, "pathcreators_job_runs_total", **failed) == 1
    assert _sample(registry, "pathcreators_job_duration_seconds_count", job_name="create_repo") == 2
    last = _sample(
        registry, "pathcreators_job_last_success_timestamp_seconds", job_name="create_repo"
    )
    assert last is not None
    assert last > 0


def test_catalog_names_match_the_documented_contract() -> None:
    """Dashboards and alert rules query these exact names; changing one breaks them."""
    gw = catalog.gateway_metrics()
    gw.requests.labels(gateway="ai", route="/v1/messages", status_class="2xx").inc()
    gw.upstream_capacity_used.labels(upstream="claude-1").set(0.5)
    catalog.quota_metrics().used.labels(event="e", team="t", quota="ai_cost").set(0.8)
    catalog.provisioning_metrics().failures.labels(step="repo").inc()
    exposed = generate_latest(REGISTRY).decode()
    for name in (
        "pathcreators_gateway_requests_total",
        "pathcreators_gateway_request_duration_seconds",
        "pathcreators_gateway_time_to_first_token_seconds",
        "pathcreators_gateway_active_streams",
        "pathcreators_gateway_upstream_requests_total",
        "pathcreators_gateway_upstream_errors_total",
        "pathcreators_gateway_upstream_capacity_used_ratio",
        "pathcreators_gateway_tokens_total",
        "pathcreators_team_quota_used_ratio",
        "pathcreators_provisioning_runs_total",
        "pathcreators_provisioning_failures_total",
    ):
        assert f"# TYPE {name.removesuffix('_total')}" in exposed, name


def test_metrics_server_serves_the_exposition_format() -> None:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert metrics.start_metrics_server(port, addr="127.0.0.1") is True
    assert metrics.start_metrics_server(port, addr="127.0.0.1") is False
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5) as response:
        body = response.read().decode()
    assert "python_info" in body


def test_declared_series_start_at_zero_so_the_first_failure_is_an_increase() -> None:
    registry = CollectorRegistry()
    declare_jobs("create_repo", "sync_members", registry=registry)
    for job in ("create_repo", "sync_members"):
        for outcome in ("succeeded", "failed"):
            labels = {"job_name": job, "outcome": outcome}
            assert _sample(registry, "pathcreators_job_runs_total", **labels) == 0
    exposed = generate_latest(registry).decode()
    assert 'job="' not in exposed  # Prometheus owns `job`; ours is job_name


def test_provisioning_steps_can_be_declared() -> None:
    prov = catalog.provisioning_metrics()
    prov.declare_steps("team_namespace_e14s3_test")
    sample = REGISTRY.get_sample_value(
        "pathcreators_provisioning_failures_total", {"step": "team_namespace_e14s3_test"}
    )
    assert sample == 0
