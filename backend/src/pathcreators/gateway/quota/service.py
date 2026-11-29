"""Quota enforcement in the gateway (GW-02 quota, GW-06, D-06).

* ``QuotaSource``: a team's limits, from its ``team_quotas`` row and its event's live spend cap
  (``DbQuotaSource``, cached ``quota_cache_seconds``).
* ``QuotaStep``: the access pipeline's last step. **Pre-check**: admits the request against
  the team's budget, tokens, requests, concurrency and token bucket in one atomic store call,
  and takes a lease.
* ``set_team_quota``: change a team's limits, checked and audited; the admin command
  (``cli.py``) and the console (``/api/console-actions``) both call it.
* ``QuotaSettler``: called by the metering sink after the response. **Reconcile**: the real
  cost replaces the lease's reservation (see ``store.py`` for the overshoot bound).

When the counter store (Redis) is down, staging and production **fail closed** (429 "we can't
check your team's AI budget right now", ``retry-after: 30``), the same policy as the sign-in
rate limiter (``security/auth/ratelimit.py``); local and test fail open, with an error log.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import (
    DEFAULT_PRICE_BOOK,
    MICROS_PER_USD,
    ModelPrice,
    PriceBook,
    TokenUsage,
    cost_micros,
)
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.access.pipeline import MESSAGES, AccessContext, AccessDenied
from pathcreators.gateway.proxy.usage import UsageRecord
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.settings import QuotaSettings
from pathcreators.gateway.quota.store import (
    Admission,
    Limits,
    QuotaStore,
    QuotaStoreUnavailableError,
    QuotaUninitializedError,
    Usage,
    Verdict,
)
from pathcreators.observability.catalog import quota_metrics
from pathcreators.spend.costs import max_ai_budget_micros

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
COUNT_TOKENS = "/v1/messages/count_tokens"
UNAVAILABLE_RETRY_SECONDS = 30


@dataclass(frozen=True)
class TeamQuotaState:
    """What the gateway needs to enforce one team's AI quota."""

    team_id: uuid.UUID
    event_id: uuid.UUID
    event_name: str
    budget_micros: int
    """The team's own AI budget (``team_quotas.budget_micros``)."""
    spend_cap_micros: int
    """The most AI the event's per-team spend cap allows, live: the cap minus the team's fixed
    costs (``spend.costs.max_ai_budget_micros``, E13.S3)."""
    token_limit: int
    request_limit: int
    rate_per_minute: int
    burst: int
    max_concurrent: int
    used: Usage
    """The database totals (seed for the live counters)."""

    @property
    def effective_budget(self) -> int:
        return min(self.budget_micros, self.spend_cap_micros)

    @property
    def capped_by_spend_cap(self) -> bool:
        return self.spend_cap_micros < self.budget_micros

    def limits(self, settings: QuotaSettings) -> Limits:
        return Limits(
            budget_micros=self.effective_budget,
            token_limit=self.token_limit,
            request_limit=self.request_limit,
            rate_per_minute=self.rate_per_minute,
            burst=self.burst,
            max_concurrent=self.max_concurrent,
            lease_seconds=settings.quota_lease_seconds,
            min_reservation_micros=settings.quota_min_reservation_micros,
            max_reservation_micros=settings.quota_max_reservation_micros,
        )


def quota_tokens(input_tokens: int, output_tokens: int, cache_creation_tokens: int) -> int:
    """What counts against a team's token limit: input, output and cache writes. Cache
    reads are left out: Claude Code re-reads its whole cached context on every turn (tens of
    thousands of tokens at 0.05-0.1x the input price), so counting them would exhaust a token
    limit long before the money; they are fully charged in the cost budget (D-06)."""
    return input_tokens + output_tokens + cache_creation_tokens


def used_ratio(used_micros: int, budget_micros: int) -> float:
    return used_micros / budget_micros if budget_micros > 0 else 1.0


class QuotaSource:
    async def quota_for(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        raise NotImplementedError

    def peek(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        """What is already in memory, without any I/O (for the settle path's gauge)."""
        raise NotImplementedError


class DbQuotaSource(QuotaSource):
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
        self._cache: dict[uuid.UUID, tuple[float, TeamQuotaState | None]] = {}

    def peek(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        hit = self._cache.get(team_id)
        return hit[1] if hit is not None else None

    async def quota_for(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        hit = self._cache.get(team_id)
        if hit is not None and self._clock() < hit[0]:
            return hit[1]
        async with self._session() as db:
            row = (
                await db.execute(
                    select(TeamQuota, Event)
                    .join(Event, Event.id == TeamQuota.event_id)
                    .where(TeamQuota.team_id == team_id, TeamQuota.service == AI)
                )
            ).one_or_none()
            # E13.S3: AI may use the cap minus the team's fixed costs, never the whole cap.
            cap = await max_ai_budget_micros(db, row[1], team_id) if row is not None else 0
        state = None
        if row is not None:
            quota, event = row
            state = TeamQuotaState(
                team_id=quota.team_id,
                event_id=quota.event_id,
                event_name=event.name,
                budget_micros=quota.budget_micros,
                spend_cap_micros=cap,
                token_limit=quota.token_limit,
                request_limit=quota.request_limit,
                rate_per_minute=quota.rate_per_minute,
                burst=quota.burst,
                max_concurrent=quota.max_concurrent,
                used=Usage(quota.used_micros, quota.used_tokens, quota.used_requests),
            )
        self._cache[team_id] = (self._clock() + self._ttl, state)
        return state


class StaticQuotaSource(QuotaSource):
    """Quotas held in memory (tests, the local demo gateway)."""

    def __init__(self, quotas: Mapping[uuid.UUID, TeamQuotaState] | None = None) -> None:
        self.quotas: dict[uuid.UUID, TeamQuotaState] = dict(quotas or {})

    async def quota_for(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        return self.quotas.get(team_id)

    def peek(self, team_id: uuid.UUID) -> TeamQuotaState | None:
        return self.quotas.get(team_id)

    def set(self, team_id: uuid.UUID, **changes: object) -> None:
        self.quotas[team_id] = replace(self.quotas[team_id], **changes)  # type: ignore[arg-type]


def _report_ratio(state: TeamQuotaState, used_micros: int) -> None:
    quota_metrics().used.labels(
        event=str(state.event_id), team=str(state.team_id), quota="ai_cost"
    ).set(round(used_ratio(used_micros, state.effective_budget), 4))


async def _admit(
    store: QuotaStore, state: TeamQuotaState, limits: Limits, *, consume: bool
) -> Admission:
    try:
        return await store.admit(state.team_id, limits, consume=consume)
    except QuotaUninitializedError:
        await store.initialize(state.team_id, state.used)
        return await store.admit(state.team_id, limits, consume=consume)


class QuotaStep:
    """The quota check, last in the access pipeline."""

    name = "quota"

    def __init__(
        self,
        source: QuotaSource,
        store: QuotaStore,
        *,
        fail_open: bool,
        settings: QuotaSettings | None = None,
        prices: PriceBookSource | None = None,
    ) -> None:
        self.source = source
        self.store = store
        self.fail_open = fail_open
        self.settings = settings or QuotaSettings()
        self.prices = prices

    async def _admission_limits(self, state: TeamQuotaState, ctx: AccessContext) -> Limits:
        """The team's limits, with the conservative admission reservation: this request's
        size at the most expensive price in the table (the model isn't known yet)."""
        limits = state.limits(self.settings)
        book = await self.prices.book() if self.prices is not None else DEFAULT_PRICE_BOOK
        priciest = max(book.prices or DEFAULT_PRICE_BOOK.prices, key=lambda p: (p.output, p.input))
        size = ctx.caller.content_length or self.settings.quota_estimate_request_bytes
        conservative = reservation_estimate(
            priciest,
            request_bytes=size,
            max_tokens=self.settings.quota_estimate_output_tokens,
            settings=self.settings,
        )
        return replace(limits, min_reservation_micros=conservative)

    async def check(self, ctx: AccessContext) -> None:
        claims = ctx.verified
        state = await self.source.quota_for(claims.team_id)
        if state is None:
            raise AccessDenied("quota_not_ready", MESSAGES["quota_not_ready"], retry_after=60)
        consume = ctx.caller.route != COUNT_TOKENS
        try:
            limits = await self._admission_limits(state, ctx)
            admission = await _admit(self.store, state, limits, consume=consume)
        except QuotaStoreUnavailableError as error:
            if self.fail_open:
                log.error("gateway.quota_unchecked", error=str(error), fail_open=True)
                return
            log.error("gateway.quota_unavailable", error=str(error), fail_open=False)
            raise AccessDenied(
                "quota_unavailable",
                MESSAGES["quota_unavailable"],
                retry_after=UNAVAILABLE_RETRY_SECONDS,
            ) from None
        _report_ratio(state, admission.usage.used_micros)
        if not admission.ok:
            raise self._denial(state, admission)
        if admission.lease:
            ctx.notes["quota_lease"] = admission.lease
            ctx.notes["quota_reserved"] = str(admission.reservation)

    def _denial(self, state: TeamQuotaState, admission: Admission) -> AccessDenied:
        event = state.event_name
        retry = self.settings.quota_rate_limit_client_retry
        match admission.verdict:
            case Verdict.BUDGET:
                if state.capped_by_spend_cap:
                    return AccessDenied(
                        "spend_cap_reached", MESSAGES["quota_spend_cap"].format(event=event)
                    )
                return AccessDenied("quota_exhausted", MESSAGES["quota_budget"].format(event=event))
            case Verdict.TOKENS:
                return AccessDenied("quota_tokens", MESSAGES["quota_tokens"].format(event=event))
            case Verdict.REQUESTS:
                return AccessDenied(
                    "quota_requests", MESSAGES["quota_requests"].format(event=event)
                )
            case Verdict.BUDGET_RESERVED:
                return AccessDenied(
                    "quota_finishing",
                    MESSAGES["quota_finishing"],
                    retry_after=admission.retry_after or 2,
                    retry=retry,
                )
            case Verdict.CONCURRENCY:
                return AccessDenied(
                    "too_many_at_once",
                    MESSAGES["too_many_at_once"].format(count=state.max_concurrent),
                    retry_after=admission.retry_after or 2,
                    retry=retry,
                )
            case _:
                seconds = admission.retry_after or 1
                return AccessDenied(
                    "rate_limited",
                    MESSAGES["rate_limited"].format(
                        wait="1 second" if seconds == 1 else f"{seconds} seconds"
                    ),
                    retry_after=seconds,
                    retry=retry,
                )


NOT_SERVED = frozenset({"capacity_busy", "upstream_error", "internal_error"})
"""Outcomes where no model answered: the request is given back to the request limit."""


def counts_as_request(route: str, outcome: str) -> bool:
    """Whether a finished request counts against the team's request limit, the same way in
    Redis and in the database: only model calls (not ``count_tokens``) that passed the checks
    and that an upstream served."""
    if route == COUNT_TOKENS or outcome in NOT_SERVED:
        return False
    return not outcome.startswith(("denied:", "refused:"))


def reservation_estimate(
    price: ModelPrice, *, request_bytes: int, max_tokens: int, settings: QuotaSettings
) -> int:
    """A p90-style cost of one request to this model: the request at the cache-read price
    (Claude Code's context is mostly cached), some fresh input, and up to
    ``quota_estimate_output_tokens`` of output."""
    output = min(max(max_tokens, 1), settings.quota_estimate_output_tokens)
    usage = TokenUsage(
        input_tokens=settings.quota_estimate_fresh_input_tokens,
        output_tokens=output,
        cache_read_input_tokens=request_bytes // 4,
    )
    estimate = cost_micros(usage, price)
    return max(
        settings.quota_min_reservation_micros,
        min(settings.quota_max_reservation_micros, estimate),
    )


class PriceBookSource(Protocol):
    async def book(self) -> PriceBook: ...


class QuotaHooks:
    """What the proxy calls while a request is in flight (never blocks it on failure):
    ``top_up`` once the model is known, ``renew`` from a long stream."""

    def __init__(self, store: QuotaStore, prices: PriceBookSource, settings: QuotaSettings) -> None:
        self.store = store
        self.prices = prices
        self.settings = settings

    async def top_up(
        self, usage: UsageRecord, model: str, max_tokens: int, request_bytes: int
    ) -> None:
        if usage.team_id is None or usage.quota_lease is None:
            return
        try:
            price = (await self.prices.book()).price_for(model)
            want = reservation_estimate(
                price, request_bytes=request_bytes, max_tokens=max_tokens, settings=self.settings
            )
            usage.quota_reserved_micros = await self.store.top_up(
                usage.team_id, usage.quota_lease, want, self._limits()
            )
        except (QuotaStoreUnavailableError, QuotaUninitializedError) as error:
            log.warning("gateway.quota_top_up_failed", error=type(error).__name__)

    def _limits(self) -> Limits:
        s = self.settings
        return Limits(
            budget_micros=0,
            token_limit=0,
            request_limit=0,
            rate_per_minute=1,
            burst=1,
            max_concurrent=1,
            min_reservation_micros=s.quota_min_reservation_micros,
            max_reservation_micros=s.quota_max_reservation_micros,
        )

    async def renew(self, usage: UsageRecord) -> None:
        if usage.team_id is None or usage.quota_lease is None:
            return
        try:
            await self.store.renew(
                usage.team_id, usage.quota_lease, self.settings.quota_lease_seconds
            )
        except (QuotaStoreUnavailableError, QuotaUninitializedError) as error:
            log.warning("gateway.quota_renew_failed", error=type(error).__name__)


class QuotaSettler:
    """Reconciles a finished request with the live counters (called by the metering sink).

    Never waits on Postgres: the counters already in Redis are updated directly; the team's
    row is read (``quota_for``) only when Redis has no counters for it at all."""

    def __init__(self, source: QuotaSource, store: QuotaStore) -> None:
        self.source = source
        self.store = store

    async def settle(self, usage: UsageRecord) -> None:
        if usage.team_id is None or (usage.quota_lease is None and usage.cost_micros <= 0):
            return  # refused before the quota step, or nothing to count
        tokens = quota_tokens(
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_creation_input_tokens,
        )
        refund = not counts_as_request(usage.route, usage.outcome)
        try:
            try:
                live = await self.store.settle(
                    usage.team_id,
                    usage.quota_lease,
                    cost_micros=usage.cost_micros,
                    tokens=tokens,
                    refund=refund,
                )
            except QuotaUninitializedError:
                state = await self.source.quota_for(usage.team_id)
                if state is None:
                    return
                await self.store.initialize(usage.team_id, state.used)
                live = await self.store.settle(
                    usage.team_id,
                    usage.quota_lease,
                    cost_micros=usage.cost_micros,
                    tokens=tokens,
                    refund=refund,
                )
        except QuotaStoreUnavailableError as error:
            # The usage record still reaches the database; the live counters catch up from
            # it if Redis lost them (``initialize``).
            log.error("gateway.quota_settle_failed", error=str(error))
            return
        state = self.source.peek(usage.team_id)
        if state is not None:
            _report_ratio(state, live.used_micros)


# --- changing a team's quota (the admin command and the console, E12.S2) --------------------

QUOTA_REASON_MAX_LENGTH = 500
MAX_BUDGET_USD = Decimal(100_000)
MAX_LIMIT = 10**12
MAX_RATE = 100_000

_LIMITS: dict[str, tuple[int, str]] = {
    # field: (smallest allowed, what it is, for messages)
    "token_limit": (0, "The token limit"),
    "request_limit": (0, "The request limit"),
    "rate_per_minute": (1, "Requests per minute"),
    "burst": (1, "The burst"),
    "max_concurrent": (1, "Requests at once"),
}

QUOTA_AUDIT_KEYS = {
    "budget_micros": "budget_usd",
    "token_limit": "tokens",
    "request_limit": "requests",
    "rate_per_minute": "rate_per_minute",
    "burst": "burst",
    "max_concurrent": "max_concurrent",
}
"""How each column is named in ``quota.changed`` details (budget in US dollars). Not
``token_limit``: the audit service removes any key with the word "token" in it as a possible
secret, so the values would be lost."""


@dataclass(frozen=True)
class QuotaChange:
    """New values for the fields to change (``None``: leave it). ``reason`` is optional and kept
    in the audit log."""

    budget_usd: Decimal | None = None
    token_limit: int | None = None
    request_limit: int | None = None
    rate_per_minute: int | None = None
    burst: int | None = None
    max_concurrent: int | None = None
    reason: str | None = None


class QuotaChangeError(ValueError):
    """A change that can't be made. ``code`` and ``message`` are for people; ``fields`` names
    the inputs that need attention; ``status`` is the HTTP status the console answers."""

    def __init__(
        self, code: str, message: str, *, status: int = 422, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.fields = fields or {}


def quota_changes(change: QuotaChange) -> dict[str, int]:
    """The ``team_quotas`` columns to set, checked against the bounds. Raises
    ``QuotaChangeError`` (``invalid_quota`` with every field that needs attention, or
    ``nothing_to_change``)."""
    problems: dict[str, str] = {}
    changes: dict[str, int] = {}
    if change.budget_usd is not None:
        if not change.budget_usd.is_finite() or change.budget_usd < 0:
            problems["budget_usd"] = "The budget can't be negative."
        elif change.budget_usd > MAX_BUDGET_USD:
            problems["budget_usd"] = f"Keep the budget under ${MAX_BUDGET_USD:,}."
        else:
            micros = (change.budget_usd * MICROS_PER_USD).quantize(Decimal(1), ROUND_HALF_UP)
            changes["budget_micros"] = int(micros)
    for field, (smallest, words) in _LIMITS.items():
        value: int | None = getattr(change, field)
        if value is None:
            continue
        largest = MAX_RATE if smallest > 0 else MAX_LIMIT
        if value < smallest:
            problems[field] = (
                f"{words} must be at least {smallest}."
                if smallest
                else f"{words} can't be negative."
            )
        elif value > largest:
            problems[field] = f"{words} must be {largest:,} or less."
        else:
            changes[field] = value
    if problems:
        count = len(problems)
        message = "1 field needs attention." if count == 1 else f"{count} fields need attention."
        raise QuotaChangeError("invalid_quota", message, fields=problems)
    if not changes:
        raise QuotaChangeError(
            "nothing_to_change", "Nothing to change: give at least one new value."
        )
    return changes


def _clean_reason(raw: str | None) -> str | None:
    text = " ".join((raw or "").split())
    if len(text) > QUOTA_REASON_MAX_LENGTH:
        message = f"Keep the reason to {QUOTA_REASON_MAX_LENGTH} characters or fewer."
        raise QuotaChangeError("invalid_quota", message, fields={"reason": message})
    return text or None


def _audited(column: str, value: int) -> int | float:
    return value / MICROS_PER_USD if column == "budget_micros" else value


@dataclass(frozen=True)
class QuotaChangeResult:
    changed: bool
    """False when every value already was that (nothing was written)."""
    quota: TeamQuota
    warnings: list[str]
    """Plain sentences about limits now below what the team has used (its AI pauses)."""


def below_usage(quota: TeamQuota) -> list[str]:
    """Which limits are now at or below what the team has already used, in words."""
    found = []
    if quota.budget_micros <= quota.used_micros and quota.used_micros > 0:
        found.append(
            f"The budget is at or below what the team has already spent"
            f" (${quota.used_micros / MICROS_PER_USD:,.2f}), so its AI pauses now."
        )
    if quota.token_limit <= quota.used_tokens and quota.used_tokens > 0:
        found.append(
            f"The token limit is at or below what the team has already used"
            f" ({quota.used_tokens:,}), so its AI pauses now."
        )
    if quota.request_limit <= quota.used_requests and quota.used_requests > 0:
        found.append(
            f"The request limit is at or below what the team has already sent"
            f" ({quota.used_requests:,}), so its AI pauses now."
        )
    return found


async def set_team_quota(
    db: AsyncSession, team: Team, change: QuotaChange, *, actor: audit.Actor
) -> QuotaChangeResult:
    """Apply ``change`` to the team's AI quota under a row lock; ``source`` becomes ``manual``
    and ``quota.changed`` is audited (before and after, ``QUOTA_AUDIT_KEYS``). Never commits.
    ``no_quota`` (409) before the team is approved; ``budget_over_cap`` (422) for a budget above
    the event's spend cap minus the team's fixed costs (``spend.costs.max_ai_budget_micros``,
    E13.S3). ``source`` is per row, so a changed quota stops following the event's defaults
    for all its limits (``provision.py``); people are told so before they save.

    Every gateway replica reads the row within ``quota_cache_seconds``; usage so far is kept,
    so lowering a limit below it pauses the team's AI at once. The event's spend cap still
    applies on top of the budget."""
    changes = quota_changes(change)
    reason = _clean_reason(change.reason)
    quota = (
        await db.execute(
            select(TeamQuota)
            .where(TeamQuota.team_id == team.id, TeamQuota.service == AI)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if quota is None:
        raise QuotaChangeError(
            "no_quota",
            f"{team.name} has no AI quota yet. Teams get one when they are approved.",
            status=409,
        )
    if "budget_micros" in changes:
        event = await db.get(Event, team.event_id)
        most = await max_ai_budget_micros(db, event, team.id) if event is not None else 0
        if changes["budget_micros"] > most:
            message = (
                f"The most AI budget this team can have is ${most / MICROS_PER_USD:,.2f}: the"
                " event's spend cap minus its hosting, database and build costs."
            )
            raise QuotaChangeError("budget_over_cap", message, fields={"budget_usd": message})
    before = {column: getattr(quota, column) for column in changes}
    changed = {column: value for column, value in changes.items() if before[column] != value}
    if not changed:
        return QuotaChangeResult(False, quota, below_usage(quota))
    for column, value in changed.items():
        setattr(quota, column, value)
    quota.source = "manual"
    details: dict[str, object] = {
        "before": {QUOTA_AUDIT_KEYS[c]: _audited(c, before[c]) for c in changed},
        "after": {QUOTA_AUDIT_KEYS[c]: _audited(c, v) for c, v in changed.items()},
    }
    if reason is not None:
        details["reason"] = reason
    await audit.record(
        db,
        actor=actor,
        action="quota.changed",
        target_type="team_quota",
        target_id=quota.id,
        event_id=team.event_id,
        team_id=team.id,
        details=details,
    )
    await db.flush()
    return QuotaChangeResult(True, quota, below_usage(quota))
