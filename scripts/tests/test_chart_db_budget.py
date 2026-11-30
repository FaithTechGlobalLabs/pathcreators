"""E14.S6 R-44: the platform's database connections fit the managed database's limit.

Every backend pod may hold its SQLAlchemy pool plus overflow, and the API and the worker a
job-queue pool too. Summed over the replicas, that must stay within about 75 % of the limit
in steady state, and within the limit while a rollout surges one extra pod of each
Deployment (maxSurge 1).
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import ENVIRONMENTS, by_kind, render_chart

TAG = ("--set-string", "image.tag=abc123")

# DigitalOcean's db-s-2vcpu-4gb (infra/terraform/envs/production/10-infra/variables.tf).
CONNECTION_LIMIT = 97
STEADY_SHARE = 0.75

# The app defaults (backend/src/pathcreators/db/settings.py, jobs/settings.py, api/jobs.py);
# backend/tests/unit/test_db_settings.py pins the same numbers.
APP_POOL_SIZE = 5
APP_MAX_OVERFLOW = 3
APP_JOBS_POOL_SIZE = 10
API_QUEUE_POOL = 2
APP_JOBS_CONCURRENCY = 8
WORKER_BACKGROUND_LOOPS = 2
"""Connections the worker's own loops may hold besides its jobs (the outbox dispatcher, the
queue-depth and metrics reports)."""


def _env(deployment: dict[str, Any]) -> dict[str, str]:
    [container] = deployment["spec"]["template"]["spec"]["containers"]
    return {e["name"]: e.get("value", "") for e in container.get("env", [])}


def _per_pod(name: str, env: dict[str, str]) -> int:
    pool = int(env.get("PATHCREATORS_DATABASE_POOL_SIZE", APP_POOL_SIZE))
    overflow = int(env.get("PATHCREATORS_DATABASE_MAX_OVERFLOW", APP_MAX_OVERFLOW))
    total = pool + overflow
    if name.endswith("-worker"):
        total += int(env.get("PATHCREATORS_JOBS_POOL_SIZE", APP_JOBS_POOL_SIZE))
    if name.endswith("-api"):
        total += API_QUEUE_POOL
    return total


def _budget(env: str) -> tuple[int, int, dict[str, int]]:
    deployments = by_kind(render_chart(env, *TAG), "Deployment")
    steady = surge = 0
    pods: dict[str, int] = {}
    for name, deployment in deployments.items():
        if not name.endswith(("-api", "-gateway", "-worker")):
            continue
        per_pod = _per_pod(name, _env(deployment))
        pods[name] = per_pod
        steady += per_pod * int(deployment["spec"]["replicas"])
        surge += per_pod * int(deployment["spec"]["strategy"]["rollingUpdate"]["maxSurge"])
    return steady, steady + surge, pods


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_database_connections_fit_the_managed_limit(env: str) -> None:
    steady, rollout, pods = _budget(env)
    assert len(pods) == 3, pods
    assert steady <= CONNECTION_LIMIT * STEADY_SHARE, (steady, pods)
    assert rollout <= CONNECTION_LIMIT, (rollout, pods)


def test_production_caps_the_gateways_pools() -> None:
    """Six gateways at the app defaults alone would take 48 of the 97."""
    _steady, _rollout, pods = _budget("production")
    assert pods["pathcreators-gateway"] == 5
    assert pods["pathcreators-worker"] == 13


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_the_worker_has_a_connection_for_every_job_it_runs(env: str) -> None:
    """Review of R-44: 8 jobs at once against a pool of 5 + 3 and a queue pool of 5 would
    leave jobs waiting on connections. Every running job, plus the worker's own loops, fits
    its pool, and the queue pool keeps one connection for listening."""
    [worker] = [d for n, d in by_kind(render_chart(env, *TAG), "Deployment").items()
                if n.endswith("-worker")]  # fmt: skip
    env_vars = _env(worker)
    concurrency = int(env_vars.get("PATHCREATORS_JOBS_CONCURRENCY", APP_JOBS_CONCURRENCY))
    pool = int(env_vars.get("PATHCREATORS_DATABASE_POOL_SIZE", APP_POOL_SIZE)) + int(
        env_vars.get("PATHCREATORS_DATABASE_MAX_OVERFLOW", APP_MAX_OVERFLOW)
    )
    queue = int(env_vars.get("PATHCREATORS_JOBS_POOL_SIZE", APP_JOBS_POOL_SIZE))
    assert pool >= concurrency + WORKER_BACKGROUND_LOOPS, (concurrency, pool)
    assert queue >= concurrency + 1, (concurrency, queue)
