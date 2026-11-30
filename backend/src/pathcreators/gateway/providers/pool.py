"""The upstream pool: tiers, load spreading, capability gate, failover (GW-13, GW-14, ADR-008).

Order for a request: the event's routing policy (``policy.py``) picks the upstreams that may
serve it and their tiers (primary first, then the fallback order; without policy tiers, each
upstream's own ``tier``). Inside a tier, a weighted round-robin (``limits.weight``, default 1)
spreads load over the keys. Upstreams that can't do tool use or streaming when the request
needs it, don't offer the model, or whose context window is smaller than the request, are
skipped. Circuit state (``health.py``) decides the rest: a **closed** upstream is tried, an
**open** one is not, a **half-open** one only by the single request that wins its probe
lease. Unhealthy upstreams are passed over, so the load lands on the healthy ones.

What an upstream's answer means (before any byte reached the builder):

====================  ============================================  ==========================
answer                meaning                                       pool action
====================  ============================================  ==========================
429                   this key is rate-limited                      trip (≥ its retry-after),
                                                                    try the next upstream
5xx, 529, transport   the upstream is failing                       trip, try the next
401; 403 with         the key itself is bad (revoked, rotated)      if the store now holds a
``authentication_``                                                 different value than the
``error``                                                           one refused: retry once
                                                                    with it (same upstream,
                                                                    one attempt, no trip);
                                                                    else trip that key, drop
                                                                    its cached value, log an
                                                                    error (alert), try next
404                   this upstream doesn't serve the model         try the next, no trip
other 4xx (400, 403,  about this request, not the key               return it to the builder,
408, 409, 413, ...)                                                 no trip
local pool timeout    our own connection pool is full               stop, no trip (local)
====================  ============================================  ==========================

Every request has an attempt budget (``max_attempts``, default 3) and tries each upstream at
most once, so a pool of N failing upstreams costs at most ``min(N, max_attempts)`` upstream
calls, and once their circuits are open, none. When nothing can serve, the gateway answers
429 "capacity busy, try again in N s" (``NoUpstreamAvailableError.retry_after``), not a
retryable 529 that would multiply the load.

After bytes have streamed, a retry could duplicate output (and tool calls), so the proxy
ends the stream with an ``error`` event instead and the next request lands elsewhere.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx2 as httpx
import structlog

from pathcreators.domain.upstreams.spec import UpstreamSpec, UpstreamType
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    CredentialStoreUnavailableError,
    ProviderAdapter,
    UpstreamRequest,
    UpstreamResponse,
    estimate_tokens,
    once,
)
from pathcreators.gateway.providers.credentials import track_use
from pathcreators.gateway.providers.health import HealthState, HealthStore
from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.gateway.providers.registry import build_adapter
from pathcreators.gateway.providers.settings import anthropic_host_problem

log = structlog.get_logger(__name__)

TRIP_STATUSES = frozenset({429, 500, 502, 503, 504, 529})
BAD_KEY_STATUSES = frozenset({401, 403})
FAILOVER_KEEP_HEALTH = frozenset({404})
MAX_ERROR_BODY_BYTES = 64 * 1024


class RequestTooLargeError(Exception):
    """The request is bigger than the context window of every upstream that could serve it."""

    def __init__(self, estimated_tokens: int) -> None:
        super().__init__("request too large for any available model")
        self.estimated_tokens = estimated_tokens


DEFAULT_POLICY = RoutingPolicy()


@dataclass(frozen=True)
class Attempt:
    """One try at one upstream. ``outcome`` and ``reason`` use the metric label values
    (``ok``/``error``/``throttled``; ``timeout``/``connect``/``5xx``/``429``/...)."""

    upstream: str
    outcome: str
    reason: str = ""
    status: int | None = None

    def describe(self) -> str:
        return f"{self.upstream}:{self.reason or self.outcome}"


@dataclass
class DispatchResult:
    upstream: UpstreamSpec
    response: UpstreamResponse
    attempts: list[Attempt] = field(default_factory=list)


class NoUpstreamAvailableError(RuntimeError):
    def __init__(
        self, attempts: list[Attempt], *, retry_after: int | None = None, local: bool = False
    ) -> None:
        super().__init__("no upstream could serve the request")
        self.attempts = attempts
        self.retry_after = retry_after
        """Seconds until an upstream should take traffic again, when known."""
        self.local = local
        """True when our own connection pool was full (no upstream is to blame)."""


def _https_or_loopback(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" or parsed.hostname in ("127.0.0.1", "localhost", "::1")


def classify_status(status: int) -> tuple[str, str]:
    if status == 429:
        return "throttled", "429"
    if status >= 500:
        return "error", "5xx"
    return "error", f"http_{status}"


def classify_transport(error: httpx.HTTPError) -> str:
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, httpx.ConnectError | httpx.NetworkError):
        return "connect"
    return "invalid_response"


def _retry_after(headers: dict[str, str]) -> int | None:
    value = headers.get("retry-after", "")
    return int(value) if value.isdigit() and 0 < int(value) <= 3600 else None


def _is_bad_key(status: int, body: bytes) -> bool:
    if status == 401:
        return True
    try:
        parsed = json.loads(body)
    except ValueError:
        return False
    error = parsed.get("error") if isinstance(parsed, dict) else None
    return isinstance(error, dict) and error.get("type") == "authentication_error"


class Pool:
    def __init__(
        self,
        specs: Sequence[UpstreamSpec],
        ctx: AdapterContext,
        health: HealthStore,
        *,
        cooldown_seconds: float = 30.0,
        require_https: bool = False,
        max_attempts: int = 3,
        anthropic_hosts: frozenset[str] = frozenset({"api.anthropic.com"}),
    ) -> None:
        self.specs = list(specs)
        self.health = health
        self.cooldown_seconds = cooldown_seconds
        self.max_attempts = max_attempts
        self._credentials = ctx.credentials
        self.adapters: dict[str, ProviderAdapter | AdapterUnavailableError] = {}
        for spec in self.specs:
            if require_https and not _https_or_loopback(spec.base_url):
                # A pool key must never travel in cleartext (staging, production).
                self.adapters[spec.name] = AdapterUnavailableError(
                    f"upstream {spec.name}: plain http is refused here; use https"
                )
                log.error("gateway.upstream_not_https", upstream=spec.name)
                continue
            if spec.type is UpstreamType.ANTHROPIC_API:
                problem = anthropic_host_problem(
                    spec.base_url, anthropic_hosts, local=not require_https
                )
                if problem:
                    self.adapters[spec.name] = AdapterUnavailableError(
                        f"upstream {spec.name}: {problem}"
                    )
                    log.error("gateway.upstream_host_refused", upstream=spec.name)
                    continue
            try:
                self.adapters[spec.name] = build_adapter(spec, ctx)
            except (AdapterUnavailableError, ValueError) as error:
                self.adapters[spec.name] = AdapterUnavailableError(str(error))

    def candidates(
        self, request: UpstreamRequest, policy: RoutingPolicy | None = None
    ) -> list[list[UpstreamSpec]]:
        """The upstreams that may serve ``request``, per tier, in failover order. Raises
        ``RequestTooLargeError`` when some upstream could serve it but none has the context
        window for it (the builder needs to shorten the conversation, not wait)."""
        able = [
            s
            for s in self.specs
            if s.enabled
            and (s.capabilities.tool_use or not request.uses_tools)
            and (s.capabilities.streaming or not request.stream)
            and s.offers(request.model)
        ]
        groups = (policy or DEFAULT_POLICY).tier_groups(able, request.model)
        estimated = estimate_tokens(request)
        fitting = [[s for s in g if estimated <= s.capabilities.context_tokens] for g in groups]
        fitting = [g for g in fitting if g]
        if groups and not fitting:
            raise RequestTooLargeError(estimated)
        return fitting

    async def _ordered(
        self, request: UpstreamRequest, policy: RoutingPolicy | None = None
    ) -> list[UpstreamSpec]:
        ordered: list[UpstreamSpec] = []
        groups = self.candidates(request, policy)
        states = await self.health.states(s.name for g in groups for s in g)
        now = self.health.now()
        for group in groups:
            # Rotate over the members that can take traffic, so a tripped member's share is
            # spread evenly over the rest instead of all landing on its neighbour.
            members = [s for s in group if not states[s.name].is_open(now)]
            resting = [s for s in group if states[s.name].is_open(now)]
            if len(members) <= 1:
                ordered += members + resting
                continue
            weights = [max(1, int(s.limits.get("weight", 1))) for s in members]
            key = hashlib.sha256(",".join(s.name for s in members).encode()).hexdigest()[:12]
            slot = await self.health.next_index(f"tier:{key}") % sum(weights)
            start = 0
            while slot >= weights[start]:
                slot -= weights[start]
                start += 1
            ordered += members[start:] + members[:start] + resting
        return ordered

    async def mark_failure(self, name: str, reason: str, *, at_least: float = 0.0) -> None:
        await self.health.record_failure(name, reason, self.cooldown_seconds, at_least=at_least)
        log.warning("gateway.upstream_unhealthy", upstream=name, reason=reason)

    async def mark_success(self, name: str) -> None:
        """Call once the response was delivered in full (stream reached ``message_stop``)."""
        await self.health.record_success(name)

    async def status(self) -> list[dict[str, object]]:
        states: dict[str, HealthState] = await self.health.states(s.name for s in self.specs)
        now = self.health.now()
        return [
            {
                "name": s.name,
                "type": s.type.value,
                "provider": s.provider,
                "level": s.capabilities.level(),
                "tier": s.tier,
                "enabled": s.enabled,
                "state": "closed"
                if states[s.name].closed()
                else ("open" if states[s.name].is_open(now) else "half-open"),
                "failures": states[s.name].failures,
                "last_error": states[s.name].last_error,
                "served": states[s.name].served,
            }
            for s in self.specs
        ]

    async def _rotated(self, spec: UpstreamSpec, refused: bytes | None) -> bool:
        """Whether the store now holds a different value for ``spec``'s credential than the
        one the upstream refused. Any failure to tell (the database blinked) counts as "no":
        the request then fails over as for any refused key."""
        refresh = getattr(self._credentials, "refresh", None)
        if refresh is None or spec.credential_id is None or refused is None:
            return False
        try:
            return bool(await refresh(spec.credential_id, refused))
        except Exception as error:
            log.error("gateway.credential_refresh_failed", upstream=spec.name,
                      error=type(error).__name__)  # fmt: skip
            return False

    def _forget_key(self, spec: UpstreamSpec) -> None:
        forget = getattr(self._credentials, "forget", None)
        if forget is not None and spec.credential_id is not None:
            forget(spec.credential_id)

    async def dispatch(
        self,
        request: UpstreamRequest,
        *,
        exclude: set[str] | None = None,
        budget: int | None = None,
        policy: RoutingPolicy | None = None,
    ) -> DispatchResult:
        """Serve ``request`` from the first upstream that can. ``exclude`` (upstreams already
        tried for this request) and ``budget`` (attempts left) carry across the proxy's
        re-dispatches, so one request never multiplies into many upstream calls."""
        tried = exclude if exclude is not None else set()
        left = self.max_attempts if budget is None else budget
        attempts: list[Attempt] = []
        not_found: DispatchResult | None = None
        waits: list[int] = []
        ordered = await self._ordered(request, policy)
        states = await self.health.states(s.name for s in ordered)
        now = self.health.now()
        for spec in ordered:
            if spec.name in tried:
                continue
            adapter = self.adapters[spec.name]
            if isinstance(adapter, AdapterUnavailableError):
                attempts.append(Attempt(spec.name, "error", "unavailable"))
                continue
            state = states[spec.name]
            if state.is_open(now):
                waits.append(state.seconds_left(now))
                continue
            if state.half_open(now) and not await self.health.try_probe(
                spec.name, self.cooldown_seconds
            ):
                waits.append(max(1, int(self.cooldown_seconds)))  # another request is probing
                continue
            if left <= 0:
                break
            left -= 1
            tried.add(spec.name)
            try:
                with track_use() as used:
                    response = await adapter.send(request)
                if response.status in BAD_KEY_STATUSES:
                    data = await _read_limited(response)
                    response = _buffered(response, data)
                    refused = used.get(spec.credential_id) if spec.credential_id else None
                    if _is_bad_key(response.status, data) and await self._rotated(spec, refused):
                        # The key was rotated while this request was on its way: the upstream
                        # refused the old value and the store holds a new one. Once more with
                        # it, on the same upstream, counted as an attempt (E12.S4).
                        attempts.append(Attempt(spec.name, "error", "key_rotated", response.status))
                        log.info("gateway.upstream_key_retried", upstream=spec.name)
                        if left <= 0:
                            continue  # no budget left: next request uses the new key
                        left -= 1
                        response = await adapter.send(request)
            except CredentialStoreUnavailableError:
                # Our database, not the upstream: never open its circuit (R-24). Counted as
                # "unavailable", which never reached the upstream.
                attempts.append(Attempt(spec.name, "error", "unavailable"))
                continue
            except AdapterUnavailableError as error:
                attempts.append(Attempt(spec.name, "error", "unavailable"))
                await self.mark_failure(spec.name, f"unavailable: {error}")
                continue
            except httpx.PoolTimeout:
                # Our own connection pool is full: a local capacity problem. Don't blame the
                # upstream, and don't make it worse by trying the others.
                attempts.append(Attempt(spec.name, "error", "local_pool_full"))
                log.error("gateway.connection_pool_full", upstream=spec.name)
                raise NoUpstreamAvailableError(attempts, retry_after=5, local=True) from None
            except httpx.HTTPError as error:
                attempts.append(Attempt(spec.name, "error", classify_transport(error)))
                await self.mark_failure(spec.name, f"transport: {type(error).__name__}")
                continue

            status = response.status
            if status in TRIP_STATUSES:
                retry_after = _retry_after(response.headers)
                await response.close()
                outcome, reason = classify_status(status)
                attempts.append(Attempt(spec.name, outcome, reason, status))
                if status == 429 and _is_count_tokens(request):
                    # count_tokens has its own upstream rate limit, so its 429 says nothing
                    # about the key's capacity for model calls. Tripping the shared circuit
                    # would let one builder looping it push every team onto "busy" (F-02).
                    log.info("gateway.count_tokens_rate_limited", upstream=spec.name)
                else:
                    await self.mark_failure(spec.name, f"http {status}", at_least=retry_after or 0)
                if retry_after:
                    waits.append(retry_after)
                continue
            if status in BAD_KEY_STATUSES:
                data = await _read_limited(response)
                if _is_bad_key(status, data):
                    attempts.append(Attempt(spec.name, "error", "bad_key", status))
                    self._forget_key(spec)
                    # An alert: a pool key was revoked or rotated without updating the store.
                    log.error("gateway.upstream_key_rejected", upstream=spec.name, status=status)
                    await self.mark_failure(spec.name, f"key rejected: http {status}")
                    continue
                attempts.append(Attempt(spec.name, "ok", "", status))  # about this request
                return DispatchResult(spec, _buffered(response, data), attempts)
            if status in FAILOVER_KEEP_HEALTH:
                data = await _read_limited(response)
                attempts.append(Attempt(spec.name, "error", "model_not_served", status))
                if not_found is None:
                    not_found = DispatchResult(spec, _buffered(response, data))
                continue
            attempts.append(Attempt(spec.name, "ok", "", status))
            return DispatchResult(spec, response, attempts)
        if not_found is not None:
            not_found.attempts = attempts
            return not_found
        raise NoUpstreamAvailableError(attempts, retry_after=min(waits) if waits else None)


def _is_count_tokens(request: UpstreamRequest) -> bool:
    return request.path.rstrip("/").endswith("/count_tokens")


async def _read_limited(response: UpstreamResponse) -> bytes:
    data = b""
    try:
        async for chunk in response.body:
            data += chunk
            if len(data) > MAX_ERROR_BODY_BYTES:
                break
    finally:
        await response.close()
    return data[:MAX_ERROR_BODY_BYTES]


def _buffered(response: UpstreamResponse, data: bytes) -> UpstreamResponse:
    return UpstreamResponse(
        response.status, response.headers, once(data), served_model=response.served_model
    )
