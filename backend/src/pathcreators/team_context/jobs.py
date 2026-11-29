"""``team_context.collect``: read every ready team's app logs (and a failed deploy's output)
every ``team_context_collect_seconds`` (HOST-05: "the last N lines within 1 minute").

It needs the orchestrator's cluster identity, so it does its work only where the orchestrator
runs (the worker; ``team_context_collect`` overrides). Elsewhere it returns at once. One
collector per process keeps its short-lived ServiceAccount tokens and the team-db values used
for redaction between runs (``collector.py``).
"""

from __future__ import annotations

from typing import Any

import structlog
from redis.asyncio import Redis

from pathcreators.integrations.github import GitHubSettings, build_github_client
from pathcreators.integrations.kubernetes import get_kubernetes_api
from pathcreators.integrations.kubernetes.logs import DeployTokenLogReader
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.jobs import JobContext, job
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.settings import Settings, get_settings
from pathcreators.team_context.collector import Collector
from pathcreators.team_context.settings import TeamContextSettings
from pathcreators.team_context.snapshots import MemorySnapshotStore, RedisSnapshotStore

log = structlog.get_logger(__name__)

COLLECT_JOB = "team_context.collect"
_SETTINGS = get_settings(TeamContextSettings)
_collector: Collector | None = None


def collecting() -> bool:
    configured = get_settings(TeamContextSettings).team_context_collect
    if configured is not None:
        return configured
    return get_settings(OrchestratorSettings).orchestrator_enabled


def _build(ctx: JobContext) -> Collector:
    core = get_settings(Settings)
    kubernetes = get_kubernetes_api()
    url = core.redis_url
    store = (
        RedisSnapshotStore(
            Redis.from_url(url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
        )
        if url is not None
        else MemorySnapshotStore()
    )
    return Collector(
        sessions=ctx.database.session,
        kubernetes=kubernetes,
        logs=DeployTokenLogReader(
            kubernetes,
            get_settings(KubernetesSettings),
            workers=get_settings(TeamContextSettings).team_context_concurrency,
        ),
        github=build_github_client(get_settings(GitHubSettings), core.environment),
        store=store,
        settings=get_settings(TeamContextSettings),
    )


@job(
    COLLECT_JOB,
    every=_SETTINGS.team_context_collect_seconds,
    timeout=max(20, _SETTINGS.team_context_collect_seconds * 3),
)
async def collect(ctx: JobContext, payload: dict[str, Any]) -> None:
    global _collector
    if not collecting():
        return
    if _collector is None:
        _collector = _build(ctx)
    teams = await _collector.collect_all()
    log.info("team_context.collected", teams=teams)
