"""The design gateway's request path (DES-02 … DES-05, DES-07, NFR-13).

For each design search, in order:

1. **Access** (``authorize``): the same pipeline as the AI gateway, built from the same steps
   (token → builder → team approved → event window, with E13.S1's close cut-off), minus the
   AI quota step. Suspensions and close-early apply at once, on every replica.
2. **Design quota and licence limits** (``design_gateway/limits.py``): the team's quota for
   the event (EVT-01 ``design_requests``), its rate, the workspace-wide Mobbin limit.
3. **Mobbin**, with the organisation key (``integrations/mobbin``). Images for the first
   results are fetched for this answer only.
4. **Metering**: counts per builder, team and event (``gateway/metering/design.py``).

Nothing about a search is kept beyond the request (DES-07): the results and images are
returned and dropped; the query never reaches a log line, a metric or a table.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.design_gateway.limits import (
    DesignAdmission,
    DesignLimiter,
    DesignLimiterUnavailableError,
    DesignLimiterUninitializedError,
    DesignLimits,
    DesignVerdict,
)
from pathcreators.design_gateway.messages import (
    LIMIT_MESSAGES,
    QUERY_TOO_SHORT,
    UPSTREAM_MESSAGES,
    wait_words,
)
from pathcreators.design_gateway.settings import DesignGatewaySettings
from pathcreators.domain.events.models import Event
from pathcreators.gateway.access.pipeline import AccessGrant, AccessPipeline, Caller
from pathcreators.gateway.metering.design import DesignUsageSink, Outcome, team_requests_used
from pathcreators.integrations.mobbin import (
    AuthRejectedError,
    DesignResult,
    Image,
    Kind,
    MobbinClient,
    MobbinError,
    NotConfiguredError,
    Platform,
    RateLimitedError,
    UnconfiguredMobbinClient,
)
from pathcreators.observability.catalog import gateway_metrics, quota_metrics

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
GATEWAY = "design"
UNAVAILABLE_RETRY_SECONDS = 30
IMAGE_TIMEOUT_SECONDS = 8.0


class DesignRefusal(Exception):  # noqa: N818 - a refusal shown to the builder, not a bug
    def __init__(self, code: str, message: str, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class SearchAnswer:
    """One search's answer. Held only while the response is written."""

    kind: Kind
    platform: str
    results: list[DesignResult]
    images: dict[str, Image]
    """By result id: the images shown to Claude."""
    used: int
    limit: int


@dataclass(frozen=True)
class DesignStatus:
    used: int
    limit: int
    mobbin: str
    """``mobbin`` (the real API), ``fake`` or ``not_configured``."""

    @property
    def left(self) -> int:
        return max(0, self.limit - self.used)


class DesignQuotaSource:
    """Each event's design quota per team (EVT-01 ``default_quotas.design_requests``)."""

    async def limit_for(self, event_id: uuid.UUID) -> int | None:
        raise NotImplementedError


class DbDesignQuotaSource(DesignQuotaSource):
    """From the ``events`` table, cached ``ttl_seconds`` (a change applies within it)."""

    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[uuid.UUID, tuple[float, int | None]] = {}

    async def limit_for(self, event_id: uuid.UUID) -> int | None:
        hit = self._cache.get(event_id)
        if hit is not None and self._clock() < hit[0]:
            return hit[1]
        async with self._session() as db:
            limit = await db.scalar(select(Event.quota_design_requests).where(Event.id == event_id))
        self._cache[event_id] = (self._clock() + self._ttl, limit)
        return limit


class StaticDesignQuotas(DesignQuotaSource):
    """Quotas held in memory (tests, the local demo gateway)."""

    def __init__(self, limits: dict[uuid.UUID, int] | None = None, default: int | None = None):
        self.limits = dict(limits or {})
        self.default = default

    async def limit_for(self, event_id: uuid.UUID) -> int | None:
        return self.limits.get(event_id, self.default)


UsedSeed = Callable[[uuid.UUID], Awaitable[int]]


def db_seed(session: SessionFactory) -> UsedSeed:
    async def seed(team_id: uuid.UUID) -> int:
        async with session() as db:
            return await team_requests_used(db, team_id)

    return seed


async def zero_seed(team_id: uuid.UUID) -> int:
    return 0


MIN_QUERY_CHARS = 2
"""Characters a search needs once surrounding and repeated spaces are dropped."""


def _status_class(code: str) -> str:
    return "2xx" if code == "served" else "5xx" if code.startswith("upstream") else "denied"


class DesignGateway:
    def __init__(
        self,
        *,
        access: AccessPipeline,
        limiter: DesignLimiter,
        quotas: DesignQuotaSource,
        mobbin: MobbinClient,
        usage: DesignUsageSink,
        seed: UsedSeed = zero_seed,
        settings: DesignGatewaySettings | None = None,
        fail_open: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        disabled: str | None = None,
    ) -> None:
        self.access = access
        self.limiter = limiter
        self.quotas = quotas
        self.mobbin = mobbin
        self.usage = usage
        self.seed = seed
        self.settings = settings or DesignGatewaySettings()
        self.fail_open = fail_open
        self.clock = clock
        self.disabled = disabled
        """Why design is switched off (a configuration error, logged at start), or None."""

    @property
    def mobbin_mode(self) -> str:
        if self.disabled:
            return "disabled"
        if isinstance(self.mobbin, UnconfiguredMobbinClient):
            return "not_configured"
        return self.mobbin.name

    async def authorize(self, token: str | None) -> AccessGrant:
        """The shared access checks. Raises ``AccessDenied``."""
        return await self.access.authorize(Caller(token=token, now=self.clock(), route="/design"))

    def limits(self, quota: int) -> DesignLimits:
        return DesignLimits(
            quota=quota,
            team_per_minute=self.settings.design_team_requests_per_minute,
            org_per_minute=self.settings.design_org_requests_per_minute,
        )

    async def _limit(self, grant: AccessGrant) -> int:
        if self.disabled:
            raise DesignRefusal("design_disabled", LIMIT_MESSAGES["design_disabled"])
        limit = await self.quotas.limit_for(grant.event_id)
        if limit is None:
            raise DesignRefusal("design_not_ready", LIMIT_MESSAGES["design_not_ready"], 60)
        return limit

    async def _seeded(self, team_id: uuid.UUID) -> None:
        await self.limiter.initialize(team_id, await self.seed(team_id))

    async def _admit(self, grant: AccessGrant, limit: int) -> DesignAdmission | None:
        """The limiter's answer, or None when it can't be asked and we fail open (local)."""
        try:
            try:
                return await self.limiter.admit(grant.team_id, self.limits(limit))
            except DesignLimiterUninitializedError:
                await self._seeded(grant.team_id)
                return await self.limiter.admit(grant.team_id, self.limits(limit))
        except DesignLimiterUnavailableError as error:
            if self.fail_open:
                log.error("design_gateway.limits_unchecked", error=str(error), fail_open=True)
                return None
            log.error("design_gateway.limits_unavailable", error=str(error), fail_open=False)
            raise DesignRefusal(
                "design_unavailable",
                LIMIT_MESSAGES["design_unavailable"],
                UNAVAILABLE_RETRY_SECONDS,
            ) from None

    def _refusal(self, admission: DesignAdmission, limit: int) -> DesignRefusal:
        wait = wait_words(admission.retry_after)
        match admission.verdict:
            case DesignVerdict.QUOTA:
                key = "design_quota" if limit > 0 else "design_quota_none"
                return DesignRefusal(key, LIMIT_MESSAGES[key].format(limit=limit))
            case DesignVerdict.PAUSED:
                return DesignRefusal(
                    "design_paused",
                    LIMIT_MESSAGES["design_paused"].format(wait=wait),
                    admission.retry_after,
                )
            case DesignVerdict.TEAM_RATE:
                return DesignRefusal(
                    "design_team_rate",
                    LIMIT_MESSAGES["design_team_rate"].format(
                        wait=wait, limit=self.settings.design_team_requests_per_minute
                    ),
                    admission.retry_after,
                )
            case _:
                return DesignRefusal(
                    "design_org_rate",
                    LIMIT_MESSAGES["design_org_rate"].format(wait=wait),
                    admission.retry_after,
                )

    def _report(self, grant: AccessGrant, admission: DesignAdmission, limit: int) -> None:
        ratio = admission.used / limit if limit > 0 else 1.0
        quota_metrics().used.labels(
            event=str(grant.event_id), team=str(grant.team_id), quota="design_requests"
        ).set(round(ratio, 4))
        gateway_metrics().upstream_capacity_used.labels(upstream="mobbin").set(
            round(admission.org_in_window / self.settings.design_org_requests_per_minute, 4)
        )

    async def status(self, grant: AccessGrant) -> DesignStatus:
        """How many design searches the team has left. Spends nothing."""
        limit = await self._limit(grant)
        try:
            used = await self.limiter.used(grant.team_id)
            if used is None:
                await self._seeded(grant.team_id)
                used = await self.limiter.used(grant.team_id)
        except DesignLimiterUnavailableError:
            used = await self.seed(grant.team_id)
        return DesignStatus(used=used or 0, limit=limit, mobbin=self.mobbin_mode)

    async def search(
        self, grant: AccessGrant, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> SearchAnswer:
        """One design search. Raises ``DesignRefusal`` with the builder's message."""
        tool = f"search_{kind}s"
        started = time.monotonic()
        code = "served"
        try:
            answer = await self._search(grant, kind, query, platform=platform, limit=limit)
        except DesignRefusal as refusal:
            code = refusal.code
            raise
        finally:
            metrics = gateway_metrics()
            metrics.requests.labels(
                gateway=GATEWAY, route=tool, status_class=_status_class(code)
            ).inc()
            metrics.duration.labels(gateway=GATEWAY, route=tool).observe(time.monotonic() - started)
            log.info(
                "design_gateway.request",
                tool=tool,
                outcome=code,
                team_id=str(grant.team_id),
                event_id=str(grant.event_id),
                builder_id=str(grant.builder_id),
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        return answer

    def _meter(self, grant: AccessGrant, tool: str, outcome: Outcome, results: int = 0) -> None:
        self.usage.add(
            event_id=grant.event_id,
            team_id=grant.team_id,
            builder_id=grant.builder_id,
            tool=tool,
            outcome=outcome,
            results=results,
        )

    async def _search(
        self, grant: AccessGrant, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> SearchAnswer:
        tool = f"search_{kind}s"
        # Before the quota: the MCP tools' schema says 2 characters, but "  a " or only spaces
        # pass it, and would spend a search on nothing (the web path checks the same, E10.S3).
        query = " ".join(query.split())[: self.settings.design_query_max_chars]
        if len(query) < MIN_QUERY_CHARS:
            raise DesignRefusal("query_too_short", QUERY_TOO_SHORT)
        quota = await self._limit(grant)
        admission = await self._admit(grant, quota)
        if admission is not None:
            self._report(grant, admission, quota)
            if not admission.ok:
                self._meter(grant, tool, "refused")
                raise self._refusal(admission, quota)
        count = max(1, min(limit, self.settings.design_max_results))
        # From here the search holds a place in the team's quota, so it is metered whatever
        # happens, also when the request is cancelled mid-flight (the ``finally``; ``add`` is
        # a dict update, no await): the database never loses a count the live counter has. A
        # cancelled search keeps its place (Mobbin may have served it) and counts as served.
        metered = False
        found = 0
        try:
            try:
                results = await self.mobbin.search(kind, query, platform=platform, limit=count)
            except MobbinError as error:
                self._meter(grant, tool, "failed")
                metered = True
                charged = await self._upstream_failed(grant, error, counted=admission is not None)
                raise self._upstream_refusal(error, charged=charged) from None
            upstream = gateway_metrics().upstream_requests
            upstream.labels(gateway=GATEWAY, upstream=self.mobbin.name, outcome="ok").inc()
            results = results[:count]
            found = len(results)
            images = await self._images(results)
        finally:
            if not metered:
                self._meter(grant, tool, "served", found)
        used = admission.used if admission is not None else 0
        return SearchAnswer(kind, platform, results, images, used, quota)

    async def _upstream_failed(self, grant: AccessGrant, error: MobbinError, counted: bool) -> bool:
        """Count the failure, give the search back to the team's quota, and pause everyone
        on a Mobbin 429. Returns whether the search is still charged: it was counted and
        giving it back failed (Redis down)."""
        metrics = gateway_metrics()
        throttled = isinstance(error, RateLimitedError)
        metrics.upstream_requests.labels(
            gateway=GATEWAY,
            upstream=self.mobbin.name,
            outcome="throttled" if throttled else "error",
        ).inc()
        metrics.upstream_errors.labels(
            gateway=GATEWAY, upstream=self.mobbin.name, reason=error.reason
        ).inc()
        log.warning("design_gateway.upstream_failed", reason=error.reason)
        charged = False
        if counted:  # Mobbin didn't serve it: give it back to the team's quota
            try:
                await self.limiter.refund(grant.team_id)
            except DesignLimiterUnavailableError as failure:
                charged = True
                log.error("design_gateway.refund_failed", error=str(failure))
        if isinstance(error, RateLimitedError):  # every replica holds off Mobbin
            try:
                await self.limiter.pause_org(error.retry_after or 60)
            except DesignLimiterUnavailableError as failure:
                log.error("design_gateway.pause_failed", error=str(failure))
        return charged

    @staticmethod
    def _upstream_refusal(error: MobbinError, *, charged: bool) -> DesignRefusal:
        """The builder's message. It says the search didn't count only when that is true."""
        retry = None
        if isinstance(error, NotConfiguredError):
            code, text = "upstream_not_configured", UPSTREAM_MESSAGES["not_configured"]
        elif isinstance(error, AuthRejectedError):
            why = (
                "the key is invalid or revoked"
                if error.status == 401
                else "the plan doesn't include API access"
            )
            code, text = "upstream_auth", UPSTREAM_MESSAGES["auth"].format(why=why)
        elif isinstance(error, RateLimitedError):
            code, retry = "upstream_rate", error.retry_after
            text = UPSTREAM_MESSAGES["rate"].format(wait=wait_words(error.retry_after))
        else:
            detail = str(error).removeprefix("Mobbin request failed (").removesuffix(")")
            code, text = "upstream_error", UPSTREAM_MESSAGES["error"].format(detail=detail)
        suffix = UPSTREAM_MESSAGES["maybe_charged" if charged else "not_charged"]
        return DesignRefusal(code, f"{text} {suffix}", retry)

    async def _images(self, results: list[DesignResult]) -> dict[str, Image]:
        """The first results' images, fetched in parallel for this answer only."""
        wanted = [r for r in results if r.image_url][: self.settings.design_images_per_search]
        if not wanted:
            return {}

        async def one(result: DesignResult) -> tuple[str, Image | None]:
            try:
                async with asyncio.timeout(IMAGE_TIMEOUT_SECONDS):
                    return result.id, await self.mobbin.image(result.image_url)
            except (TimeoutError, MobbinError):
                return result.id, None

        found = await asyncio.gather(*(one(r) for r in wanted))
        return {rid: image for rid, image in found if image is not None}
