"""Upstream pool: tiered routing, health and failover (GW-13, GW-14, GW-15).

Order of candidates for a request:
  1. tiers in policy order;
  2. inside a tier, healthy upstreams in round-robin order (spreads load over keys);
  3. capability gate: skip upstreams that can't do tool use / streaming when asked;
  4. as a last resort, upstreams whose circuit is open (half-open probe).

An upstream fails over when it can't be reached, has no credential, or answers
429 / 5xx / 529 / 401 / 403 *before* any byte reached the builder. A 404
(model not found on that upstream) also fails over, but does not open the
circuit: the upstream is healthy, it just doesn't serve that model. After
bytes have streamed, a retry would duplicate output, so the gateway ends the
stream in a way Claude Code itself retries (see app.py) and the next request
lands on the next healthy upstream.
"""

from __future__ import annotations

import fnmatch
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from gateway.adapters import AdapterUnavailable, ProviderAdapter, UpstreamResponse, _noop, _once, build_adapter
from gateway.config import GatewayConfig, UpstreamConfig

log = logging.getLogger("gateway.pool")

FAILOVER_STATUSES = {401, 403, 408, 409, 429, 500, 502, 503, 504, 529}
# Fail over, but leave the upstream's health alone (model not found on this upstream).
FAILOVER_KEEP_HEALTH = {404}


@dataclass
class Health:
    failures: int = 0
    open_until: float = 0.0
    last_error: str = ""
    served: int = 0

    def healthy(self, now: float) -> bool:
        return now >= self.open_until


@dataclass
class Attempt:
    upstream: str
    outcome: str


@dataclass
class DispatchResult:
    upstream: UpstreamConfig
    response: UpstreamResponse
    attempts: list[Attempt] = field(default_factory=list)


class NoUpstreamAvailable(RuntimeError):
    def __init__(self, attempts: list[Attempt]) -> None:
        super().__init__("no upstream could serve the request")
        self.attempts = attempts


class Pool:
    def __init__(self, cfg: GatewayConfig, client: httpx.AsyncClient, clock: Any = time.monotonic) -> None:
        self.cfg = cfg
        self.clock = clock
        self.by_id = {u.id: u for u in cfg.upstreams}
        self.health = {u.id: Health() for u in cfg.upstreams}
        self.adapters: dict[str, ProviderAdapter | AdapterUnavailable] = {}
        for u in cfg.upstreams:
            try:
                self.adapters[u.id] = build_adapter(u, cfg, client)
            except AdapterUnavailable as e:
                self.adapters[u.id] = e
        self._rr = {i: itertools.count() for i in range(len(cfg.policy.tiers))}

    # --- policy ---------------------------------------------------------
    def resolve_model(self, requested: str) -> str:
        """GW-11: disallowed models are mapped to the event default."""
        pol = self.cfg.policy
        if any(fnmatch.fnmatch(requested, pat) for pat in pol.allowed_models):
            return requested
        return pol.default_model or requested

    def candidates(self, body: dict[str, Any]) -> list[UpstreamConfig]:
        now = self.clock()
        needs_tools = bool(body.get("tools"))
        needs_stream = bool(body.get("stream"))
        healthy: list[UpstreamConfig] = []
        tripped: list[UpstreamConfig] = []
        for ti, tier in enumerate(self.cfg.policy.tiers):
            ups = [self.by_id[i] for i in tier if i in self.by_id and self.by_id[i].enabled]
            ups = [u for u in ups if (u.capabilities.tool_use or not needs_tools) and (u.capabilities.streaming or not needs_stream)]
            if not ups:
                continue
            start = next(self._rr[ti]) % len(ups)
            for u in ups[start:] + ups[:start]:
                (healthy if self.health[u.id].healthy(now) else tripped).append(u)
        return healthy + tripped

    # --- health ---------------------------------------------------------
    def mark_failure(self, upstream_id: str, reason: str) -> None:
        h = self.health[upstream_id]
        h.failures += 1
        h.last_error = reason
        h.open_until = self.clock() + self.cfg.policy.cooldown_seconds * min(2 ** (h.failures - 1), 8)
        log.warning("upstream %s marked unhealthy: %s", upstream_id, reason)

    def mark_success(self, upstream_id: str) -> None:
        """Called by the gateway once the response has been delivered in full
        (stream reached message_stop, or the whole body was read)."""
        h = self.health[upstream_id]
        h.failures, h.open_until, h.served = 0, 0.0, h.served + 1

    def status(self) -> list[dict[str, Any]]:
        now = self.clock()
        return [
            {"id": u.id, "type": u.type, "enabled": u.enabled, "healthy": self.health[u.id].healthy(now),
             "failures": self.health[u.id].failures, "last_error": self.health[u.id].last_error, "served": self.health[u.id].served}
            for u in self.cfg.upstreams
        ]

    # --- dispatch -------------------------------------------------------
    async def dispatch(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> DispatchResult:
        attempts: list[Attempt] = []
        not_found: DispatchResult | None = None
        for up in self.candidates(body):
            adapter = self.adapters[up.id]
            if isinstance(adapter, AdapterUnavailable):
                attempts.append(Attempt(up.id, f"unavailable: {adapter}"))
                continue
            try:
                resp = await adapter.send(path, body, headers, query)
            except AdapterUnavailable as e:
                attempts.append(Attempt(up.id, f"unavailable: {e}"))
                self.mark_failure(up.id, str(e))
                continue
            except httpx.HTTPError as e:
                attempts.append(Attempt(up.id, f"transport: {type(e).__name__}"))
                self.mark_failure(up.id, type(e).__name__)
                continue
            if resp.status in FAILOVER_STATUSES:
                await resp.close()
                attempts.append(Attempt(up.id, f"http {resp.status}"))
                self.mark_failure(up.id, f"http {resp.status}")
                continue
            if resp.status in FAILOVER_KEEP_HEALTH:
                data = await resp.read_all()
                attempts.append(Attempt(up.id, f"http {resp.status} (model not served here)"))
                if not_found is None:  # returned as-is if no other upstream serves the model
                    not_found = DispatchResult(up, UpstreamResponse(resp.status, resp.headers, _once(data), _noop, resp.served_model), [])
                continue
            attempts.append(Attempt(up.id, f"http {resp.status}"))
            return DispatchResult(up, resp, attempts)
        if not_found is not None:
            not_found.attempts = attempts
            return not_found
        raise NoUpstreamAvailable(attempts)
