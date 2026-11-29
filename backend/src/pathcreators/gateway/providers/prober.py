"""Active health checks (GW-14, ADR-008 "add an active health probe").

Passive health (a failed request opens the circuit) only notices trouble when a builder hits
it, and an open circuit only closes when a request dares to probe it. The prober runs in the
gateway every ``gateway_health_probe_seconds`` (30 s) and, for each enabled upstream:

* **closed** (healthy): checks it once per interval across all replicas (a lease in the
  health store), so a dead upstream is taken out of rotation before a builder meets it;
* **open** (cooling down): leaves it alone;
* **half-open** (cooled down): takes the same probe lease a request would, and closes the
  circuit when the check passes, so recovered upstreams take traffic again without waiting.

A check is the adapter's ``probe()``: a free call where the API has one (``count_tokens`` on
Anthropic, Bedrock and Vertex; ``GET /models`` on OpenAI-compatible providers). Answers: 2xx,
400 and 404 mean reachable with a working credential; 401/403, 429, 5xx and transport errors
mean unhealthy.
"""

from __future__ import annotations

import asyncio
import contextlib

import httpx2 as httpx
import structlog

from pathcreators.gateway.providers.base import AdapterUnavailableError
from pathcreators.gateway.providers.live import LivePool
from pathcreators.gateway.providers.pool import Pool

log = structlog.get_logger(__name__)

HEALTHY_PROBE_STATUSES = frozenset({200, 400, 404})
PROBE_TIMEOUT_SECONDS = 10.0


async def probe_once(pool: Pool, interval: float) -> dict[str, str]:
    """Probe what is due; returns ``{upstream: "ok" | "failed: …" | "skipped"}``."""
    results: dict[str, str] = {}
    specs = [s for s in pool.specs if s.enabled]
    states = await pool.health.states(s.name for s in specs)
    now = pool.health.now()
    for spec in specs:
        adapter = pool.adapters.get(spec.name)
        probe = getattr(adapter, "probe", None)
        state = states[spec.name]
        if probe is None or isinstance(adapter, AdapterUnavailableError) or state.is_open(now):
            results[spec.name] = "skipped"
            continue
        lease = f"{spec.name}:active" if state.closed() else spec.name
        ttl = interval if state.closed() else pool.cooldown_seconds
        if not await pool.health.try_probe(lease, ttl):
            results[spec.name] = "skipped"  # another replica (or a request) is on it
            continue
        try:
            async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                status = await probe()
        except (httpx.HTTPError, AdapterUnavailableError, TimeoutError) as error:
            reason = f"probe: {type(error).__name__}"
        else:
            reason = "" if status in HEALTHY_PROBE_STATUSES else f"probe: http {status}"
        if reason:
            results[spec.name] = f"failed: {reason}"
            await pool.mark_failure(spec.name, reason)
        else:
            results[spec.name] = "ok"
            if not state.closed():
                await pool.mark_success(spec.name)
                log.info("gateway.upstream_recovered", upstream=spec.name)
    return results


class HealthProber:
    def __init__(self, upstreams: LivePool, *, interval_seconds: float) -> None:
        self._upstreams = upstreams
        self._interval = interval_seconds
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._interval > 0 and self._task is None:
            self._task = asyncio.create_task(self._run(), name="upstream-health-prober")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            try:
                await probe_once(await self._upstreams.pool(), self._interval)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # never let the prober die
                log.error("gateway.health_probe_failed", error=type(error).__name__)
