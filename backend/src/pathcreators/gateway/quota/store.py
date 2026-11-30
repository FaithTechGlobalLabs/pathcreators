"""Live quota counters, token buckets and in-flight leases per team (GW-06, GW-02 quota).

Every gateway replica shares them through Redis (``RedisQuotaStore``); each operation is one
Lua script, so a check and its update are **atomic** across replicas, and time is Redis's own
clock (``TIME``), so replicas with skewed clocks agree. ``MemoryQuotaStore`` has the same
semantics for one process (tests, a local gateway without Redis).

Per team (keys hash-tagged ``{team}`` so they live on one Redis Cluster slot):

* ``pc:gw:quota:{team}``: ``used`` (micro-dollars), ``tokens``, ``requests``, ``settled``
  (requests that cost something), the bucket (``bt`` tokens, ``bts`` last refill), the
  ``count_tokens`` bucket (``ct``, ``cts``) and ``init``;
* ``...:leases`` (sorted set, lease id → expiry) and ``...:resv`` (hash, lease id → reserved
  micro-dollars): the requests in flight.

**Admit** (before the body is read), in this order: the limits (cost budget, tokens,
requests: a team that is out is refused without spending a bucket token), then the budget
*including what in-flight requests have reserved*, then concurrency, then the token bucket. An
admitted request takes a lease and reserves the larger of the team's average cost per request
and a **conservative** estimate: the request's size at the most expensive price in the table
(the model isn't known before the body is read), within the reservation settings.

``count_tokens`` (``consume=False``) costs nothing and takes no lease, but it still reaches the
shared upstream pool, so it has **its own token bucket** per team, with the team's rate and
burst (F-02, threat model): a builder looping it is refused with ``rate``, and neither it nor
model calls eat into the other's bucket.

**Top up** (once the proxy knows the model): the reservation is **set** to the larger of the
team's average and that model's estimate (``service.reservation_estimate``). It usually
goes down (a Haiku request releases most of what it held), so near the end of a budget a burst
waits a moment (``quota_finishing``, retried by Claude Code) instead of slipping through. A
team that has only used Haiku so far has a tiny average, and its first concurrent Opus
requests still each hold an Opus-sized amount from the moment they are admitted.

**Renew**: a streaming request extends its lease every ``quota_lease_renew_seconds`` (30 s);
leases last ``quota_lease_seconds`` (120 s), so a replica that crashed mid-stream frees its
team's places and reservations within two minutes.

**Settle** (after the response, from the metering sink): drop the lease and its reservation,
add the real cost and tokens, and give the request back (``refund``) when no upstream served
it, so the request limit counts only requests that reached a model.

**Allowed overshoot.** Usage is only known after a response, so a team can end slightly over
its budget. Admission needs ``used + reserved < budget``, so near the limit only requests
whose reservations fit get in; the overshoot is the sum, over the requests in flight when the
budget runs out, of ``max(0, actual cost - reservation)``. The reservation is the larger of the
team's average and the per-model estimate (input at the cache-read price, 2,000 fresh input
tokens and up to 4,096 output tokens at the model's prices), so a request exceeds it only when
it writes more than about 4,096 output tokens or more uncached input than that. The real bound:

    overshoot <= max_concurrent x (max output tokens - 4,096) x output price

worst case (every request in flight at once writing a maximal answer), and in practice about
one request's tail: with the defaults (12 in flight) and Opus 5.5 that is a few cents on a
$40 budget. Requests arriving together can't slip past it: each is admitted against the
others' conservative reservations, which are only lowered once their model is known. (Only
the model's estimate after the top-up bounds the tail; a reservation never drops below the
team's average.) The team page shows at most 100 %.

**Redis lost its data** (restart without persistence): the hash is gone, ``admit``/``settle``
report it (``QuotaUninitializedError``) and the caller seeds the counters from the database
totals (``initialize``, set-if-absent), which are at most one metering flush behind.
"""

from __future__ import annotations

import math
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

KEY_PREFIX = "pc:gw:quota:"
KEY_TTL_SECONDS = 30 * 24 * 3600
"""Idle team counters expire after a month (the database keeps the totals)."""


class QuotaStoreUnavailableError(RuntimeError):
    """The counter store can't be reached. Staging and production fail closed on this."""


class QuotaUninitializedError(RuntimeError):
    """The store has no counters for the team yet (first request, or Redis lost them)."""


class Verdict(StrEnum):
    OK = "ok"
    BUDGET = "budget"
    """The cost budget (or spend cap) is used up."""
    TOKENS = "tokens"
    REQUESTS = "requests"
    BUDGET_RESERVED = "budget_reserved"
    """Under budget, but requests in flight have reserved the rest: try again shortly."""
    CONCURRENCY = "concurrency"
    RATE = "rate"


@dataclass(frozen=True)
class Limits:
    budget_micros: int
    token_limit: int
    request_limit: int
    rate_per_minute: int
    burst: int
    max_concurrent: int
    lease_seconds: int = 120
    min_reservation_micros: int = 1_000
    max_reservation_micros: int = 500_000


@dataclass(frozen=True)
class Usage:
    used_micros: int = 0
    used_tokens: int = 0
    used_requests: int = 0
    reserved_micros: int = 0
    in_flight: int = 0


@dataclass(frozen=True)
class Admission:
    verdict: Verdict
    usage: Usage
    lease: str | None = None
    retry_after: int | None = None
    reservation: int = 0
    """What this request's lease reserved (0 when refused)."""

    @property
    def ok(self) -> bool:
        return self.verdict is Verdict.OK


class QuotaStore(Protocol):
    async def admit(self, team_id: uuid.UUID, limits: Limits, *, consume: bool = True) -> Admission:
        """Check and (with ``consume``) take a place. Raises ``QuotaUninitializedError`` or
        ``QuotaStoreUnavailableError``."""
        ...

    async def top_up(self, team_id: uuid.UUID, lease: str, reservation: int, limits: Limits) -> int:
        """Set the lease's reservation to the larger of ``reservation`` (the model's estimate)
        and the team's average, within the limits' min and max; returns what it holds now
        (0 if the lease is gone). It can lower an admission's conservative reservation."""
        ...

    async def renew(self, team_id: uuid.UUID, lease: str, lease_seconds: int) -> bool:
        """Extend a live lease; False if it already expired."""
        ...

    async def settle(
        self,
        team_id: uuid.UUID,
        lease: str | None,
        *,
        cost_micros: int,
        tokens: int,
        refund: bool = False,
    ) -> Usage: ...

    async def initialize(self, team_id: uuid.UUID, usage: Usage) -> None:
        """Seed the counters if they are absent (never overwrites live counters)."""
        ...

    async def usage(self, team_id: uuid.UUID) -> Usage | None: ...


def _new_lease() -> str:
    return uuid.uuid4().hex


# --- in memory ------------------------------------------------------------------------------


@dataclass
class _Team:
    used: int = 0
    tokens: int = 0
    requests: int = 0
    settled: int = 0
    bucket: float | None = None
    bucket_at: float = 0.0
    count_bucket: float | None = None
    count_bucket_at: float = 0.0
    leases: dict[str, tuple[float, int]] = field(default_factory=dict)
    """lease → (expires at, reserved)."""

    def expire(self, now: float) -> None:
        for lease, (expires, _) in list(self.leases.items()):
            if expires <= now:
                del self.leases[lease]

    def snapshot(self) -> Usage:
        reserved = sum(r for _, r in self.leases.values())
        return Usage(self.used, self.tokens, self.requests, reserved, len(self.leases))


class MemoryQuotaStore:
    """One process's counters, with the same rules as the Lua scripts."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock: Callable[[], float] = clock or time.time
        self._teams: dict[uuid.UUID, _Team] = {}

    def _now(self) -> float:
        return float(self._clock())

    def _team(self, team_id: uuid.UUID) -> _Team:
        team = self._teams.get(team_id)
        if team is None:
            raise QuotaUninitializedError(str(team_id))
        return team

    async def admit(self, team_id: uuid.UUID, limits: Limits, *, consume: bool = True) -> Admission:
        team = self._team(team_id)
        now = self._now()
        team.expire(now)

        def out(verdict: Verdict, retry: int | None = None) -> Admission:
            return Admission(verdict, team.snapshot(), None, retry)

        reserved = team.snapshot().reserved_micros
        if team.used >= limits.budget_micros:
            return out(Verdict.BUDGET)
        if team.tokens >= limits.token_limit:
            return out(Verdict.TOKENS)
        if team.requests >= limits.request_limit:
            return out(Verdict.REQUESTS)
        rate = limits.rate_per_minute / 60.0
        if not consume:
            # count_tokens: its own bucket, so it can't flood the shared upstreams (F-02).
            count = float(limits.burst) if team.count_bucket is None else team.count_bucket
            since = now if team.count_bucket is None else team.count_bucket_at
            count = min(float(limits.burst), count + max(0.0, now - since) * rate)
            team.count_bucket_at = now
            if count < 1:
                team.count_bucket = count
                return out(Verdict.RATE, max(1, math.ceil((1 - count) / rate)))
            team.count_bucket = count - 1
            return out(Verdict.OK)
        if team.used + reserved >= limits.budget_micros:
            return out(Verdict.BUDGET_RESERVED, 2)
        if len(team.leases) >= limits.max_concurrent:
            return out(Verdict.CONCURRENCY, 2)
        bucket = float(limits.burst) if team.bucket is None else team.bucket
        last = now if team.bucket is None else team.bucket_at
        bucket = min(float(limits.burst), bucket + max(0.0, now - last) * rate)
        team.bucket_at = now
        if bucket < 1:
            team.bucket = bucket
            return out(Verdict.RATE, max(1, math.ceil((1 - bucket) / rate)))
        team.bucket = bucket - 1
        reservation = limits.min_reservation_micros
        if team.settled > 0:
            reservation = team.used // team.settled
        reservation = max(
            limits.min_reservation_micros, min(limits.max_reservation_micros, reservation)
        )
        lease = _new_lease()
        team.requests += 1
        team.leases[lease] = (now + limits.lease_seconds, reservation)
        return Admission(Verdict.OK, team.snapshot(), lease, None, reservation)

    async def top_up(self, team_id: uuid.UUID, lease: str, reservation: int, limits: Limits) -> int:
        team = self._team(team_id)
        held = team.leases.get(lease)
        if held is None:
            return 0
        average = team.used // team.settled if team.settled > 0 else 0
        value = max(
            limits.min_reservation_micros,
            min(limits.max_reservation_micros, max(reservation, average)),
        )
        team.leases[lease] = (held[0], value)
        return value

    async def renew(self, team_id: uuid.UUID, lease: str, lease_seconds: int) -> bool:
        team = self._team(team_id)
        now = self._now()
        team.expire(now)
        held = team.leases.get(lease)
        if held is None:
            return False
        team.leases[lease] = (now + lease_seconds, held[1])
        return True

    async def settle(
        self,
        team_id: uuid.UUID,
        lease: str | None,
        *,
        cost_micros: int,
        tokens: int,
        refund: bool = False,
    ) -> Usage:
        team = self._team(team_id)
        if lease:
            team.leases.pop(lease, None)
        team.used += max(0, cost_micros)
        team.tokens += max(0, tokens)
        if cost_micros > 0:
            team.settled += 1
        if refund and lease:
            team.requests = max(0, team.requests - 1)
        return team.snapshot()

    async def initialize(self, team_id: uuid.UUID, usage: Usage) -> None:
        if team_id not in self._teams:
            self._teams[team_id] = _Team(
                used=usage.used_micros,
                tokens=usage.used_tokens,
                requests=usage.used_requests,
                settled=usage.used_requests,
            )

    async def usage(self, team_id: uuid.UUID) -> Usage | None:
        team = self._teams.get(team_id)
        return None if team is None else team.snapshot()

    def forget(self, team_id: uuid.UUID) -> None:
        """Drop a team's counters (tests: what a Redis restart does)."""
        self._teams.pop(team_id, None)


# --- Redis ----------------------------------------------------------------------------------

# ARGV[1] is the time in seconds, or '' to use Redis's own clock (production).
_NOW = """
local now = tonumber(ARGV[1])
if now == nil then
  local t = redis.call('TIME')
  now = tonumber(t[1]) + tonumber(t[2]) / 1000000
end
"""

_COMMON = """
local H, L, R = KEYS[1], KEYS[2], KEYS[3]
if redis.call('HEXISTS', H, 'init') == 0 then return {'uninit'} end
"""

ADMIT_LUA = (
    _COMMON
    + _NOW
    + """
local lease, lease_ttl = ARGV[2], tonumber(ARGV[3])
local budget, token_limit, request_limit = tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])
local rate, burst, max_conc = tonumber(ARGV[7]), tonumber(ARGV[8]), tonumber(ARGV[9])
local min_res, max_res, key_ttl = tonumber(ARGV[10]), tonumber(ARGV[11]), tonumber(ARGV[12])
local consume = ARGV[13] == '1'

for _, id in ipairs(redis.call('ZRANGEBYSCORE', L, '-inf', now)) do
  redis.call('HDEL', R, id)
  redis.call('ZREM', L, id)
end
local reserved = 0
for _, v in ipairs(redis.call('HVALS', R)) do reserved = reserved + tonumber(v) end
local h = redis.call('HMGET', H, 'used', 'tokens', 'requests', 'settled', 'bt', 'bts', 'ct', 'cts')
local used, tokens = tonumber(h[1]) or 0, tonumber(h[2]) or 0
local requests, settled = tonumber(h[3]) or 0, tonumber(h[4]) or 0
local inflight = redis.call('ZCARD', L)

local function out(verdict, retry, granted, res)
  return {verdict, tostring(used), tostring(tokens), tostring(requests), tostring(reserved),
          tostring(inflight), tostring(retry or 0), granted or '', tostring(res or 0)}
end

if used >= budget then return out('budget') end
if tokens >= token_limit then return out('tokens') end
if requests >= request_limit then return out('requests') end
if not consume then
  -- count_tokens: its own bucket, so it can't flood the shared upstreams (F-02).
  local ct, cts = tonumber(h[7]), tonumber(h[8])
  if ct == nil or cts == nil then ct, cts = burst, now end
  ct = math.min(burst, ct + math.max(0, now - cts) * rate)
  redis.call('EXPIRE', H, key_ttl)
  if ct < 1 then
    redis.call('HSET', H, 'ct', tostring(ct), 'cts', tostring(now))
    return out('rate', math.max(1, math.ceil((1 - ct) / rate)))
  end
  redis.call('HSET', H, 'ct', tostring(ct - 1), 'cts', tostring(now))
  return out('ok')
end
if used + reserved >= budget then return out('budget_reserved', 2) end
if inflight >= max_conc then return out('concurrency', 2) end

local bt, bts = tonumber(h[5]), tonumber(h[6])
if bt == nil or bts == nil then bt, bts = burst, now end
bt = math.min(burst, bt + math.max(0, now - bts) * rate)
if bt < 1 then
  redis.call('HSET', H, 'bt', tostring(bt), 'bts', tostring(now))
  return out('rate', math.max(1, math.ceil((1 - bt) / rate)))
end

local res = min_res
if settled > 0 then res = math.floor(used / settled) end
res = math.max(min_res, math.min(max_res, res))
requests = requests + 1
redis.call('HSET', H, 'bt', tostring(bt - 1), 'bts', tostring(now), 'requests', requests)
redis.call('ZADD', L, now + lease_ttl, lease)
redis.call('HSET', R, lease, res)
reserved = reserved + res
inflight = inflight + 1
for _, k in ipairs({H, L, R}) do redis.call('EXPIRE', k, key_ttl) end
return out('ok', 0, lease, res)
"""
)

TOP_UP_LUA = (
    _COMMON
    + """
local lease, want = ARGV[1], tonumber(ARGV[2])
local min_res, max_res = tonumber(ARGV[3]), tonumber(ARGV[4])
if redis.call('ZSCORE', L, lease) == false then return {'gone', '0'} end
local h = redis.call('HMGET', H, 'used', 'settled')
local used, settled = tonumber(h[1]) or 0, tonumber(h[2]) or 0
local avg = 0
if settled > 0 then avg = math.floor(used / settled) end
local value = math.max(min_res, math.min(max_res, math.max(want, avg)))
redis.call('HSET', R, lease, value)
return {'ok', tostring(value)}
"""
)

RENEW_LUA = (
    _COMMON
    + _NOW
    + """
local lease, ttl = ARGV[2], tonumber(ARGV[3])
local expires = redis.call('ZSCORE', L, lease)
if expires == false or tonumber(expires) <= now then
  redis.call('ZREM', L, lease)
  redis.call('HDEL', R, lease)
  return {'gone'}
end
redis.call('ZADD', L, 'XX', now + ttl, lease)
return {'ok'}
"""
)

SETTLE_LUA = (
    _COMMON
    + """
local lease, cost, tok, key_ttl = ARGV[1], tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
local refund = ARGV[5] == '1'
if lease ~= '' then
  redis.call('HDEL', R, lease)
  redis.call('ZREM', L, lease)
end
local used = redis.call('HINCRBY', H, 'used', cost)
local tokens = redis.call('HINCRBY', H, 'tokens', tok)
if cost > 0 then redis.call('HINCRBY', H, 'settled', 1) end
local requests = tonumber(redis.call('HGET', H, 'requests')) or 0
if refund and lease ~= '' and requests > 0 then
  requests = redis.call('HINCRBY', H, 'requests', -1)
end
local reserved = 0
for _, v in ipairs(redis.call('HVALS', R)) do reserved = reserved + tonumber(v) end
local inflight = redis.call('ZCARD', L)
redis.call('EXPIRE', H, key_ttl)
return {'ok', tostring(used), tostring(tokens), tostring(requests), tostring(reserved),
        tostring(inflight)}
"""
)

INIT_LUA = """
local H = KEYS[1]
if redis.call('HEXISTS', H, 'init') == 1 then return 0 end
redis.call('HSET', H, 'init', '1', 'used', ARGV[1], 'tokens', ARGV[2], 'requests', ARGV[3],
           'settled', ARGV[3])
redis.call('EXPIRE', H, tonumber(ARGV[4]))
return 1
"""


def _keys(prefix: str, team_id: uuid.UUID) -> list[str]:
    base = f"{prefix}{{{team_id}}}"
    return [base, f"{base}:leases", f"{base}:resv"]


def _text(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _usage(row: list[object]) -> Usage:
    nums = [int(float(_text(v))) for v in row[1:6]]
    return Usage(*nums)


class RedisQuotaStore:
    """Counters shared by every gateway replica. Errors raise ``QuotaStoreUnavailableError``:
    the caller decides between failing closed (staging, production) and open (local).

    Time is Redis's ``TIME`` unless a ``clock`` is given (tests move time by hand)."""

    def __init__(
        self,
        redis: Redis,
        *,
        prefix: str = KEY_PREFIX,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._redis = redis
        self._prefix = prefix
        self._clock = clock
        self._admit = redis.register_script(ADMIT_LUA)
        self._top_up = redis.register_script(TOP_UP_LUA)
        self._renew = redis.register_script(RENEW_LUA)
        self._settle = redis.register_script(SETTLE_LUA)
        self._init = redis.register_script(INIT_LUA)

    def _now(self) -> str:
        return "" if self._clock is None else repr(float(self._clock()))

    async def _run(self, script: object, team_id: uuid.UUID, args: list[str | int]) -> list[object]:
        try:
            row: list[object] = await script(keys=_keys(self._prefix, team_id), args=args)  # type: ignore[operator]
        except (RedisError, OSError) as error:
            raise QuotaStoreUnavailableError(type(error).__name__) from None
        if _text(row[0]) == "uninit":
            raise QuotaUninitializedError(str(team_id))
        return row

    async def admit(self, team_id: uuid.UUID, limits: Limits, *, consume: bool = True) -> Admission:
        args: list[str | int] = [
            self._now(),
            _new_lease(),
            limits.lease_seconds,
            limits.budget_micros,
            limits.token_limit,
            limits.request_limit,
            repr(limits.rate_per_minute / 60.0),
            limits.burst,
            limits.max_concurrent,
            limits.min_reservation_micros,
            limits.max_reservation_micros,
            KEY_TTL_SECONDS,
            "1" if consume else "0",
        ]
        row = await self._run(self._admit, team_id, args)
        retry = int(_text(row[6]))
        granted = _text(row[7]) or None
        return Admission(
            Verdict(_text(row[0])), _usage(row), granted, retry or None, int(_text(row[8]))
        )

    async def top_up(self, team_id: uuid.UUID, lease: str, reservation: int, limits: Limits) -> int:
        args: list[str | int] = [
            lease,
            max(0, reservation),
            limits.min_reservation_micros,
            limits.max_reservation_micros,
        ]
        row = await self._run(self._top_up, team_id, args)
        return int(_text(row[1]))

    async def renew(self, team_id: uuid.UUID, lease: str, lease_seconds: int) -> bool:
        row = await self._run(self._renew, team_id, [self._now(), lease, lease_seconds])
        return _text(row[0]) == "ok"

    async def settle(
        self,
        team_id: uuid.UUID,
        lease: str | None,
        *,
        cost_micros: int,
        tokens: int,
        refund: bool = False,
    ) -> Usage:
        args: list[str | int] = [
            lease or "",
            max(0, cost_micros),
            max(0, tokens),
            KEY_TTL_SECONDS,
            "1" if refund else "0",
        ]
        return _usage(await self._run(self._settle, team_id, args))

    async def initialize(self, team_id: uuid.UUID, usage: Usage) -> None:
        args = [usage.used_micros, usage.used_tokens, usage.used_requests, KEY_TTL_SECONDS]
        try:
            await self._init(keys=_keys(self._prefix, team_id)[:1], args=args)
        except (RedisError, OSError) as error:
            raise QuotaStoreUnavailableError(type(error).__name__) from None

    async def usage(self, team_id: uuid.UUID) -> Usage | None:
        h, leases, resv = _keys(self._prefix, team_id)
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                pipe.hmget(h, "init", "used", "tokens", "requests")
                pipe.hvals(resv)
                pipe.zcard(leases)
                row, reserved, inflight = await pipe.execute()
        except (RedisError, OSError) as error:
            raise QuotaStoreUnavailableError(type(error).__name__) from None
        if row[0] is None:
            return None
        used, tokens, requests = (int(_text(v or 0)) for v in row[1:4])
        return Usage(used, tokens, requests, sum(int(_text(v)) for v in reserved), int(inflight))
