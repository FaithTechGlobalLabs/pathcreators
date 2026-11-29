"""``alerts.evaluate`` on the worker: every ``PATHCREATORS_ALERTS_CHECK_SECONDS`` (60 s).

Evaluates every alert rule (``evaluate.py``), commits the crossings with their
``alert.fired`` outbox events, then queues an outbox dispatch so the email and chat
subscribers deliver them at once (the outbox's 60 s sweep is the fallback). Run it now with
``python -m pathcreators.jobs run alerts.evaluate``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from redis.asyncio import Redis

from pathcreators.alerts.evaluate import RedisHealthReader, UpstreamHealthReader, evaluate
from pathcreators.alerts.settings import AlertSettings
from pathcreators.jobs import JobContext, Retry, job
from pathcreators.jobs.builtin import enqueue_dispatch
from pathcreators.settings import Settings, get_settings

log = structlog.get_logger(__name__)

EVALUATE_JOB = "alerts.evaluate"


@asynccontextmanager
async def health_reader() -> AsyncIterator[UpstreamHealthReader | None]:
    """The gateway's shared circuit-breaker state, when Redis is configured."""
    redis_url = get_settings(Settings).redis_url
    if redis_url is None:
        yield None
        return
    client = Redis.from_url(
        redis_url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2
    )
    try:
        yield RedisHealthReader(client)
    finally:
        await client.aclose()


@job(
    EVALUATE_JOB,
    every=get_settings(AlertSettings).alerts_check_seconds,
    retry=Retry(max_attempts=2, base_seconds=10, max_seconds=30),
    timeout=max(30, get_settings(AlertSettings).alerts_check_seconds - 5),
)
async def evaluate_alerts(ctx: JobContext, payload: dict[str, Any]) -> None:
    async with health_reader() as health:
        report = await evaluate(ctx.database, health=health)
    if report.sent or report.sent_late:
        await enqueue_dispatch(ctx.runner)(ctx.database)
