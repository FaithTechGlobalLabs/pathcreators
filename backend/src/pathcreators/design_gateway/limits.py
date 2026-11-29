"""Design quotas and the licence's aggregate limit, live, in Redis (DES-03, DES-04, NFR-13).

One atomic check per design request (a Lua script, so every gateway replica agrees), in
this order; the first that fails refuses the request **without spending anything**:

1. **The team's design quota**: requests used so far against its limit for the event (the
   event's ``default_quotas.design_requests``, EVT-01). Shown as "design quota reached".
2. **Mobbin paused**: Mobbin itself answered 429; every replica stops calling it until its
   ``Retry-After`` has passed (``pause_org``), so we never hammer the organisation account.
3. **The team's rate**: requests in the last rolling minute, all its builders together.
4. **The workspace's rate**: Mobbin requests in the last rolling minute, **every team
   together** (Mobbin allows 60 per 60 s per workspace, ADR-003; the default, 50, leaves
   headroom). This is the licence limit,
   enforced as configuration (``design_org_requests_per_minute``).

Admitted, it counts the request against the quota and both windows at once. A request that
Mobbin didn't serve (an error, its own 429) is given back to the team's quota
(``refund``), but stays in the workspace window: Mobbin counted it.

Keys share the hash tag ``{design}`` so one script can touch them in Redis Cluster (the
traffic is tiny: at most the workspace limit per minute). Time is Redis's own clock.
Nothing about a request is stored except the counts (DES-07): no query, no result.

When Redis lost the team's counter (first request, or a restart without persistence) the
script says so and the caller seeds it from the database totals (``initialize``), which
are at most one metering flush behind.

``MemoryDesignLimiter`` has the same rules for one process (tests, a local gateway without
Redis). ``tests/design_gateway/limit_scenarios.py`` runs the same scenarios against both.
"""

from __future__ import annotations

import math
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

KEY_PREFIX = "pc:gw:design:{design}:"
WINDOW_SECONDS = 60
TEAM_KEY_TTL_SECONDS = 30 * 24 * 3600


class DesignLimiterUnavailableError(RuntimeError):
    """Redis can't be reached. Staging and production fail closed on this."""


class DesignLimiterUninitializedError(RuntimeError):
    """No counter for the team yet: seed it from the database (``initialize``)."""


class DesignVerdict(StrEnum):
    OK = "ok"
    QUOTA = "quota"
    PAUSED = "paused"
    TEAM_RATE = "team_rate"
    ORG_RATE = "org_rate"


@dataclass(frozen=True)
class DesignLimits:
    quota: int
    """Design requests the team may make for the event."""
    team_per_minute: int
    org_per_minute: int


@dataclass(frozen=True)
class DesignAdmission:
    verdict: DesignVerdict
    used: int
    """The team's requests used, including this one when admitted."""
    retry_after: int | None = None
    org_in_window: int = 0
    """Workspace requests in the rolling minute (after this one, when admitted)."""

    @property
    def ok(self) -> bool:
        return self.verdict is DesignVerdict.OK


class DesignLimiter(Protocol):
    window_seconds: int

    async def admit(self, team_id: uuid.UUID, limits: DesignLimits) -> DesignAdmission: ...
    async def initialize(self, team_id: uuid.UUID, used: int) -> None: ...
    async def refund(self, team_id: uuid.UUID) -> None: ...
    async def pause_org(self, seconds: int) -> None: ...
    async def used(self, team_id: uuid.UUID) -> int | None: ...


ADMIT_LUA = """
local used = redis.call('HGET', KEYS[1], 'used')
if not used then return {'uninit', 0, 0, 0} end
used = tonumber(used)
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', now - window)
local org = redis.call('ZCARD', KEYS[3])
if used >= tonumber(ARGV[1]) then return {'quota', used, 0, org} end
local pause = redis.call('PTTL', KEYS[4])
if pause > 0 then return {'paused', used, math.ceil(pause / 1000), org} end
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now - window)
if redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[2]) then
  local oldest = tonumber(redis.call('ZRANGE', KEYS[2], 0, 0, 'WITHSCORES')[2])
  return {'team_rate', used, math.max(1, math.ceil((oldest + window - now) / 1000)), org}
end
if org >= tonumber(ARGV[3]) then
  local oldest = tonumber(redis.call('ZRANGE', KEYS[3], 0, 0, 'WITHSCORES')[2])
  return {'org_rate', used, math.max(1, math.ceil((oldest + window - now) / 1000)), org}
end
redis.call('HINCRBY', KEYS[1], 'used', 1)
redis.call('EXPIRE', KEYS[1], ARGV[6])
redis.call('ZADD', KEYS[2], now, ARGV[5])
redis.call('PEXPIRE', KEYS[2], window)
redis.call('ZADD', KEYS[3], now, ARGV[5])
redis.call('PEXPIRE', KEYS[3], window)
return {'ok', used + 1, 0, org + 1}
"""

REFUND_LUA = """
local used = tonumber(redis.call('HGET', KEYS[1], 'used') or '0')
if used > 0 then redis.call('HINCRBY', KEYS[1], 'used', -1) end
return 1
"""

INIT_LUA = """
redis.call('HSETNX', KEYS[1], 'used', ARGV[1])
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""


def _text(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class RedisDesignLimiter:
    """Shared by every gateway replica. Redis errors raise ``DesignLimiterUnavailableError``."""

    def __init__(
        self, redis: Redis, *, prefix: str = KEY_PREFIX, window_seconds: int = WINDOW_SECONDS
    ) -> None:
        self._redis = redis
        self._prefix = prefix
        self.window_seconds = window_seconds
        self._admit = redis.register_script(ADMIT_LUA)
        self._refund = redis.register_script(REFUND_LUA)
        self._init = redis.register_script(INIT_LUA)

    def _team(self, team_id: uuid.UUID) -> str:
        return f"{self._prefix}team:{team_id}"

    def _keys(self, team_id: uuid.UUID) -> list[str]:
        return [
            self._team(team_id),
            f"{self._prefix}rate:{team_id}",
            f"{self._prefix}org",
            f"{self._prefix}paused",
        ]

    async def admit(self, team_id: uuid.UUID, limits: DesignLimits) -> DesignAdmission:
        args: list[str | int] = [
            limits.quota,
            limits.team_per_minute,
            limits.org_per_minute,
            self.window_seconds * 1000,
            uuid.uuid4().hex,
            TEAM_KEY_TTL_SECONDS,
        ]
        try:
            row = await self._admit(keys=self._keys(team_id), args=args)
        except (RedisError, OSError) as error:
            raise DesignLimiterUnavailableError(type(error).__name__) from None
        verdict = _text(row[0])
        if verdict == "uninit":
            raise DesignLimiterUninitializedError(str(team_id))
        retry = int(row[2])
        return DesignAdmission(
            DesignVerdict(verdict), int(row[1]), retry or None, org_in_window=int(row[3])
        )

    async def initialize(self, team_id: uuid.UUID, used: int) -> None:
        try:
            await self._init(keys=[self._team(team_id)], args=[used, TEAM_KEY_TTL_SECONDS])
        except (RedisError, OSError) as error:
            raise DesignLimiterUnavailableError(type(error).__name__) from None

    async def refund(self, team_id: uuid.UUID) -> None:
        try:
            await self._refund(keys=[self._team(team_id)], args=[])
        except (RedisError, OSError) as error:
            raise DesignLimiterUnavailableError(type(error).__name__) from None

    async def pause_org(self, seconds: int) -> None:
        try:
            await self._redis.set(f"{self._prefix}paused", "1", px=max(1, seconds) * 1000)
        except (RedisError, OSError) as error:
            raise DesignLimiterUnavailableError(type(error).__name__) from None

    async def used(self, team_id: uuid.UUID) -> int | None:
        try:
            value = await self._redis.hget(self._team(team_id), "used")
        except (RedisError, OSError) as error:
            raise DesignLimiterUnavailableError(type(error).__name__) from None
        return None if value is None else int(value)


@dataclass
class _Team:
    used: int
    window: deque[float] = field(default_factory=deque)


class MemoryDesignLimiter:
    """The same rules for one process (tests, a local gateway without Redis)."""

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, window_seconds: int = WINDOW_SECONDS
    ) -> None:
        self._clock = clock
        self.window_seconds = window_seconds
        self._teams: dict[uuid.UUID, _Team] = {}
        self._org: deque[float] = deque()
        self._paused_until = 0.0

    def _trim(self, window: deque[float], now: float) -> None:
        while window and window[0] <= now - self.window_seconds:
            window.popleft()

    def _wait(self, oldest: float, now: float) -> int:
        return max(1, math.ceil(oldest + self.window_seconds - now))

    async def admit(self, team_id: uuid.UUID, limits: DesignLimits) -> DesignAdmission:
        team = self._teams.get(team_id)
        if team is None:
            raise DesignLimiterUninitializedError(str(team_id))
        now = self._clock()
        self._trim(self._org, now)
        org = len(self._org)
        if team.used >= limits.quota:
            return DesignAdmission(DesignVerdict.QUOTA, team.used, org_in_window=org)
        if self._paused_until > now:
            wait = math.ceil(self._paused_until - now)
            return DesignAdmission(DesignVerdict.PAUSED, team.used, wait, org)
        self._trim(team.window, now)
        if len(team.window) >= limits.team_per_minute:
            wait = self._wait(team.window[0], now)
            return DesignAdmission(DesignVerdict.TEAM_RATE, team.used, wait, org)
        if org >= limits.org_per_minute:
            return DesignAdmission(
                DesignVerdict.ORG_RATE, team.used, self._wait(self._org[0], now), org
            )
        team.used += 1
        team.window.append(now)
        self._org.append(now)
        return DesignAdmission(DesignVerdict.OK, team.used, org_in_window=org + 1)

    async def initialize(self, team_id: uuid.UUID, used: int) -> None:
        self._teams.setdefault(team_id, _Team(used))

    async def refund(self, team_id: uuid.UUID) -> None:
        team = self._teams.get(team_id)
        if team is not None and team.used > 0:
            team.used -= 1

    async def pause_org(self, seconds: int) -> None:
        self._paused_until = max(self._paused_until, self._clock() + max(1, seconds))

    async def used(self, team_id: uuid.UUID) -> int | None:
        team = self._teams.get(team_id)
        return None if team is None else team.used
