"""Evaluate every alert rule and record crossings (E12.S3, OPS-04, NFR-04).

The worker's ``alerts.evaluate`` job (``jobs.py``) calls ``evaluate`` every minute.

**Which events.** Team alerts (setup failed, repository, quota) cover events starting within
``alerts_lookahead_days`` until ``alerts_after_event_hours`` after they end: teams are set up
days before the event. Gateway-error and builder-token alerts cover events whose AI window is
open (plus the hour a token keeps working after the close), since only those use AI. When an
event leaves evaluation, whatever still fires for it is cleared.

**Platform alerts.** Upstreams are shared by every event, so "near its limit" and "unhealthy"
are one alert each (no event), sent to the platform's managers (admins and managers of every
event: ``delivery.platform_managers``), not once per event.

**Facts**, read with a fixed number of statements per run (the overview's two per event, and
one each for upstream traffic, event traffic, token networks and token bursts, filtered by
event through the ``(event_id, ...)`` indexes):

* every team's readiness and usage from the console overview (``event_overview``), whose
  "needs attention" rules the team alerts reuse;
* upstream traffic in the last minute and the gateway's circuit-breaker state, read straight
  from Redis (``RedisHealthReader``). If Redis can't be read, health is *unknown*: the
  "unhealthy" rule is skipped, never cleared;
* each event's AI requests and failures in the error window (``ai_usage_records``);
* each builder token's networks (``token_network_sightings``, dual-stack pairs counted once:
  ``rules.count_networks``) and request burst (``ai_usage_records``).

**Crossings.** Per scope (an event, or the platform), in one transaction under an advisory
lock: a condition that holds and was not firing *fires* (``fire_count`` + 1). It is sent
unless the rate limit holds it back (``rules.suppression``: superseded, cooldown, hourly
limit); a held-back alert is asked again on every run while it still fires, and sent as soon
as the limit allows. Sending writes an ``alert_sends`` row (the hourly limit counts these)
and an ``alert.fired`` domain event in the outbox, which the email and chat subscribers
deliver (``subscribers.py``). A firing alert whose condition no longer holds is *cleared*,
which re-arms it. Every fire, late send and clear is audited. Running twice changes nothing.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.alerts.models import AlertKind, AlertSend, AlertState
from pathcreators.alerts.models import TokenNetworkSighting as Sighting
from pathcreators.alerts.rules import (
    ERROR_OUTCOMES,
    OUTAGE_OUTCOMES,
    PLATFORM_KINDS,
    RANK,
    Condition,
    EventTraffic,
    TokenFacts,
    UpstreamFacts,
    count_networks,
    gateway_condition,
    no_upstream_healthy,
    outage_condition,
    suppression,
    team_conditions,
    teams_disk_condition,
    token_conditions,
    upstream_conditions,
)
from pathcreators.alerts.settings import AlertSettings
from pathcreators.console_overview.service import event_overview
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceMatrix, device_matrix
from pathcreators.domain.upstreams.models import Upstream
from pathcreators.gateway.metering.models import AIUsageRecord as Usage
from pathcreators.integrations.teams_database import TeamsDatabaseSettings
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.security.device.models import BuilderToken
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

ACTOR = audit.Actor.system("alerts")
FIRED_EVENT = "alert.fired"
TOKEN_GRACE = timedelta(hours=1)
"""A builder token keeps working this long after the window closes (device settings)."""
TEAM_KINDS = frozenset(
    {
        AlertKind.PROVISIONING_FAILED,
        AlertKind.REPO_FAILED,
        AlertKind.QUOTA_80,
        AlertKind.QUOTA_100,
    }
)
EVENT_KINDS = frozenset(AlertKind) - PLATFORM_KINDS
HEALTH_PREFIX = "pc:gw:"
"""The gateway's ``RedisHealthStore`` key prefix (``gateway/providers/health.py``)."""


class AlertEvaluationError(RuntimeError):
    """Some scopes couldn't be evaluated (the others were); the job retries."""


class UpstreamHealthReader(Protocol):
    async def failures(self, names: Sequence[str]) -> dict[str, tuple[int, str]] | None:
        """Failures in a row and the last error per upstream, or None if unknown now."""
        ...


class RedisHealthReader:
    """Reads the circuit-breaker state the gateway replicas share in Redis, read-only.

    The gateway's own ``RedisHealthStore`` falls back to an in-memory copy when Redis fails,
    which in this process would read as "everything healthy" and clear real alerts. This
    reader reads the same hashes (``<prefix>upstream:<name>``) directly and answers None (health
    unknown) on any Redis error, so the evaluator skips the rule instead.
    """

    def __init__(self, redis: Redis, *, prefix: str = HEALTH_PREFIX) -> None:
        self._redis = redis
        self._prefix = prefix

    async def failures(self, names: Sequence[str]) -> dict[str, tuple[int, str]] | None:
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for name in names:
                    pipe.hmget(f"{self._prefix}upstream:{name}", ["failures", "last_error"])
                rows = await pipe.execute()
        except (RedisError, OSError) as error:
            log.warning("alerts.health_unknown", error=type(error).__name__)
            return None
        out: dict[str, tuple[int, str]] = {}
        for name, (failures, last_error) in zip(names, rows, strict=True):
            out[name] = (int(failures or 0), _text(last_error))
        return out


def _text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value) if value is not None else ""


@dataclass
class EvaluationReport:
    events: int = 0
    fired: list[tuple[uuid.UUID | None, str, str]] = field(default_factory=list)
    """(event or None for the platform, kind, subject) of every crossing, sent or not."""
    sent: int = 0
    sent_late: int = 0
    suppressed: int = 0
    cleared: int = 0

    def kinds_fired(self, event_id: uuid.UUID | None) -> set[str]:
        return {k for e, k, _ in self.fired if e == event_id}


# --- reading facts -------------------------------------------------------------------------


def _team_window(event: Event, now: datetime, settings: AlertSettings) -> bool:
    return event.starts_at < now + timedelta(
        days=settings.alerts_lookahead_days
    ) and event.ends_at > now - timedelta(hours=settings.alerts_after_event_hours)


async def _events(
    db: AsyncSession, now: datetime, settings: AlertSettings
) -> tuple[list[Event], set[uuid.UUID]]:
    """Events to evaluate, and which of them are live (AI window open, plus the grace)."""
    team_scope = and_(
        Event.starts_at < now + timedelta(days=settings.alerts_lookahead_days),
        Event.ends_at > now - timedelta(hours=settings.alerts_after_event_hours),
    )
    live_scope = and_(Event.window_opens_at <= now, Event.window_closes_at + TOKEN_GRACE > now)
    events = list(
        (
            await db.scalars(
                select(Event).where(or_(team_scope, live_scope)).order_by(Event.starts_at)
            )
        ).all()
    )
    live = {e.id for e in events if e.window_opens_at <= now < e.window_closes_at + TOKEN_GRACE}
    return events, live


async def _upstreams(
    db: AsyncSession,
    live: set[uuid.UUID],
    now: datetime,
    health: UpstreamHealthReader | None,
) -> tuple[list[UpstreamFacts], bool]:
    """Every enabled upstream with its last minute of traffic (across live events) and its
    circuit-breaker failures. The bool says whether health was known."""
    rows = (
        await db.execute(
            select(Upstream.name, Upstream.limits)
            .where(Upstream.enabled.is_(True))
            .order_by(Upstream.name)
        )
    ).all()
    if not rows:
        return [], True
    traffic: dict[str, tuple[int, int]] = {}
    if live:
        tokens = Usage.input_tokens + Usage.output_tokens + Usage.cache_creation_input_tokens
        for name, requests, used in (
            await db.execute(
                select(Usage.upstream, func.count(), func.coalesce(func.sum(tokens), 0))
                .where(Usage.event_id.in_(live), Usage.occurred_at > now - timedelta(minutes=1))
                .group_by(Usage.upstream)
            )
        ).all():
            traffic[name] = (int(requests), int(used))
    known: dict[str, tuple[int, str]] | None = None
    if health is not None:
        try:
            known = await health.failures([r.name for r in rows])
        except Exception as error:
            log.warning("alerts.health_unavailable", error=type(error).__name__)
            known = None
    facts = [
        UpstreamFacts(
            name=r.name,
            limits={k: int(v) for k, v in dict(r.limits or {}).items() if _is_int(v)},
            requests_last_minute=traffic.get(r.name, (0, 0))[0],
            tokens_last_minute=traffic.get(r.name, (0, 0))[1],
            failures=(known or {}).get(r.name, (0, ""))[0],
            last_error=(known or {}).get(r.name, (0, ""))[1],
        )
        for r in rows
    ]
    return facts, known is not None


async def _teams_db_bytes(db: AsyncSession) -> int:
    """Every team database together, as the size job last measured them."""
    total = await db.scalar(select(func.coalesce(func.sum(TeamEnvironment.database_size_bytes), 0)))
    return int(total or 0)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


async def _traffic(
    db: AsyncSession,
    live: set[uuid.UUID],
    now: datetime,
    settings: AlertSettings,
    *,
    outage: bool = False,
) -> dict[uuid.UUID, EventTraffic]:
    """Requests and failed requests per live event. With ``outage`` (no upstream healthy),
    "capacity busy" counts as failed too."""
    if not live:
        return {}
    outcomes = ERROR_OUTCOMES | OUTAGE_OUTCOMES if outage else ERROR_OUTCOMES
    failed = or_(Usage.status >= 500, Usage.outcome.in_(sorted(outcomes)))
    rows = (
        await db.execute(
            select(Usage.event_id, func.count(), func.count().filter(failed))
            .where(
                Usage.event_id.in_(live),
                Usage.occurred_at > now - timedelta(seconds=settings.alerts_error_window_seconds),
            )
            .group_by(Usage.event_id)
        )
    ).all()
    return {e: EventTraffic(int(n), int(errors)) for e, n, errors in rows}


@dataclass
class _TokenAcc:
    team_id: uuid.UUID
    user_id: uuid.UUID
    networks: int = 0
    network_requests: int = 0
    burst_requests: int = 0


async def _tokens(
    db: AsyncSession, live: set[uuid.UUID], now: datetime, settings: AlertSettings
) -> dict[uuid.UUID, list[TokenFacts]]:
    """Builder tokens over a network or burst threshold, per event."""
    if not live:
        return {}
    found: dict[tuple[uuid.UUID, uuid.UUID], _TokenAcc] = {}
    since = now - timedelta(minutes=settings.alerts_token_network_window_minutes)
    in_window = and_(Sighting.event_id.in_(live), Sighting.minute > since)
    # Distinct refs is an upper bound on networks (pairing only lowers it): only tokens over
    # the threshold by that measure are looked at in detail.
    candidates = (
        select(Sighting.token_id)
        .where(in_window)
        .group_by(Sighting.token_id)
        .having(func.count(func.distinct(Sighting.network_ref)) >= settings.alerts_token_networks)
    )
    seen: dict[uuid.UUID, list[tuple[str, int, datetime]]] = defaultdict(list)
    meta: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = {}
    requests: dict[uuid.UUID, int] = defaultdict(int)
    for token_id, event_id, team_id, user_id, ref, family, minute, count in (
        await db.execute(
            select(
                Sighting.token_id,
                Sighting.event_id,
                Sighting.team_id,
                BuilderToken.user_id,
                Sighting.network_ref,
                Sighting.family,
                Sighting.minute,
                Sighting.requests,
            )
            .join(BuilderToken, BuilderToken.id == Sighting.token_id)
            .where(in_window, Sighting.token_id.in_(candidates))
        )
    ).all():
        seen[token_id].append((ref, int(family), minute))
        meta[token_id] = (event_id, team_id, user_id)
        requests[token_id] += int(count)
    for token_id, rows in seen.items():
        networks = count_networks(rows)
        if networks < settings.alerts_token_networks:
            continue
        event_id, team_id, user_id = meta[token_id]
        acc = found.setdefault((event_id, token_id), _TokenAcc(team_id, user_id))
        acc.networks, acc.network_requests = networks, requests[token_id]
    burst = timedelta(seconds=settings.alerts_token_burst_window_seconds)
    for burst_token, burst_event, burst_team, builder, count in (
        await db.execute(
            select(Usage.token_id, Usage.event_id, Usage.team_id, Usage.builder_id, func.count())
            .where(
                Usage.event_id.in_(live),
                Usage.occurred_at > now - burst,
                Usage.token_id.is_not(None),
                Usage.builder_id.is_not(None),
            )
            .group_by(Usage.token_id, Usage.event_id, Usage.team_id, Usage.builder_id)
            .having(func.count() >= settings.alerts_token_burst_requests)
        )
    ).all():
        if burst_token is None or builder is None:  # pragma: no cover - filtered in SQL
            continue
        acc = found.setdefault((burst_event, burst_token), _TokenAcc(burst_team, builder))
        acc.burst_requests = int(count)
    out: dict[uuid.UUID, list[TokenFacts]] = defaultdict(list)
    for (event_id, token_id), acc in found.items():
        out[event_id].append(
            TokenFacts(
                token_id=token_id,
                team_id=acc.team_id,
                user_id=acc.user_id,
                networks=acc.networks,
                network_requests=acc.network_requests,
                burst_requests=acc.burst_requests,
            )
        )
    return out


# --- crossings -----------------------------------------------------------------------------


def _scope(column: object, event_id: uuid.UUID | None) -> object:
    return column == event_id if event_id is not None else column.is_(None)  # type: ignore[attr-defined]


async def _send(
    db: AsyncSession,
    state: AlertState,
    *,
    now: datetime,
    late: bool,
) -> None:
    """Record a send and hand it to the outbox (the email and chat subscribers)."""
    await db.flush()  # the alert's row first: the send refers to it
    send = AlertSend(id=uuid.uuid4(), alert_id=state.id, event_id=state.event_id, sent_at=now)
    send.late = late
    db.add(send)
    state.last_notified_at = now
    state.suppressed_reason = None
    await outbox.emit(
        db,
        FIRED_EVENT,
        payload={
            "alert_id": state.id,
            "send_id": send.id,
            "kind": state.kind,
            "subject": state.subject,
            "fire_count": state.fire_count,
        },
        event_id=state.event_id,
        team_id=state.team_id,
    )


async def apply(
    db: AsyncSession,
    event_id: uuid.UUID | None,
    conditions: Iterable[Condition],
    *,
    evaluated: frozenset[AlertKind] | set[AlertKind],
    now: datetime,
    settings: AlertSettings,
    report: EvaluationReport,
) -> None:
    """Fire, send (rate-limited, held-back ones as soon as allowed) and clear one scope's
    alerts: an event's, or the platform's (``event_id`` None). Adds to ``db``'s transaction;
    the caller commits. Only kinds in ``evaluated`` are cleared when absent."""
    active = {c.key: c for c in conditions}
    # One evaluation per scope at a time (a queued run next to the scheduled one): the second
    # waits here, then sees the first's states and has nothing new to fire.
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts:{event_id}", 0)))
    )
    states = {
        (s.kind, s.subject): s
        for s in (
            await db.scalars(
                select(AlertState).where(_scope(AlertState.event_id, event_id)).with_for_update()  # type: ignore[arg-type]
            )
        ).all()
    }
    sent_this_hour = int(
        await db.scalar(
            select(func.count()).where(
                _scope(AlertSend.event_id, event_id),  # type: ignore[arg-type]
                AlertSend.sent_at > now - timedelta(hours=1),
            )
        )
        or 0
    )
    firing_now = set(active)
    order = sorted(active.items(), key=lambda kv: (RANK[kv[1].kind], kv[0][1]))
    for key, cond in order:
        state = states.get(key)
        if state is not None and state.firing:
            state.details = cond.details  # still firing: keep the numbers current
            held = state.suppressed_reason
            if held is None:
                continue  # sent already
            reason = suppression(
                kind=cond.kind,
                subject=cond.subject,
                last_notified_at=state.last_notified_at,
                now=now,
                settings=settings,
                sent_this_hour=sent_this_hour,
                firing_now=firing_now,
            )
            if reason is not None:
                state.suppressed_reason = reason.value
                continue
            await _send(db, state, now=now, late=True)
            sent_this_hour += 1
            report.sent_late += 1
            await audit.record(
                db,
                actor=ACTOR,
                action="alert.sent_late",
                target_type="alert",
                target_id=state.id,
                event_id=event_id,
                team_id=state.team_id,
                details={"kind": state.kind, "subject": state.subject, "held_for": held},
            )
            continue
        if state is None:
            state = AlertState(
                id=uuid.uuid4(),
                event_id=event_id,
                kind=cond.kind.value,
                subject=cond.subject,
                fire_count=0,
            )
            db.add(state)
            states[key] = state
        reason = suppression(
            kind=cond.kind,
            subject=cond.subject,
            last_notified_at=state.last_notified_at,
            now=now,
            settings=settings,
            sent_this_hour=sent_this_hour,
            firing_now=firing_now,
        )
        state.team_id = cond.team_id
        state.firing = True
        state.fired_at = now
        state.fire_count = (state.fire_count or 0) + 1
        state.details = cond.details
        state.suppressed_reason = reason.value if reason is not None else None
        report.fired.append((event_id, cond.kind.value, cond.subject))
        if reason is None:
            await _send(db, state, now=now, late=False)
            sent_this_hour += 1
            report.sent += 1
        else:
            report.suppressed += 1
        await audit.record(
            db,
            actor=ACTOR,
            action="alert.fired",
            target_type="alert",
            target_id=state.id,
            event_id=event_id,
            team_id=cond.team_id,
            details={
                "kind": cond.kind.value,
                "subject": cond.subject,
                "sent": reason is None,
                "suppressed_reason": reason.value if reason is not None else None,
                "fire_count": state.fire_count,
            },
        )
        log.info(
            "alerts.fired",
            kind=cond.kind.value,
            event_id=str(event_id) if event_id else None,
            sent=reason is None,
            suppressed_reason=reason.value if reason is not None else None,
        )
    for key, state in states.items():
        if not state.firing or key in active or AlertKind(state.kind) not in evaluated:
            continue
        await _clear(db, state, now, report)


async def _clear(
    db: AsyncSession, state: AlertState, now: datetime, report: EvaluationReport
) -> None:
    state.firing = False
    state.cleared_at = now
    report.cleared += 1
    await audit.record(
        db,
        actor=ACTOR,
        action="alert.cleared",
        target_type="alert",
        target_id=state.id,
        event_id=state.event_id,
        team_id=state.team_id,
        details={"kind": state.kind, "subject": state.subject},
    )


async def evaluate(
    database: Database,
    *,
    now: datetime | None = None,
    settings: AlertSettings | None = None,
    health: UpstreamHealthReader | None = None,
) -> EvaluationReport:
    """One pass over every rule for the platform and every event in scope (module docstring)."""
    now = now or datetime.now(UTC)
    settings = settings or get_settings(AlertSettings)
    report = EvaluationReport()
    if not settings.alerts_enabled:
        return report
    db_limit = get_settings(TeamsDatabaseSettings).teams_database_size_limit_mb
    matrix = device_matrix()
    async with database.session() as db:
        events, live = await _events(db, now, settings)
        upstreams, health_known = await _upstreams(db, live, now, health)
        teams_db_bytes = await _teams_db_bytes(db)
        outage = health_known and no_upstream_healthy(upstreams, settings)
        traffic = await _traffic(db, live, now, settings, outage=outage)
        tokens = await _tokens(db, live, now, settings)
    failed: list[str] = []

    platform: set[AlertKind] = set(PLATFORM_KINDS)
    if not health_known:
        platform.discard(AlertKind.UPSTREAM_UNHEALTHY)
    total_outage = outage_condition(upstreams, settings) if health_known else None
    disk = teams_disk_condition(
        teams_db_bytes, get_settings(TeamsDatabaseSettings).teams_database_server_disk_mb, settings
    )
    try:
        async with database.session() as db:
            await apply(
                db,
                None,
                [c for u in upstreams for c in upstream_conditions(u, settings)]
                + [c for c in (disk, total_outage) if c is not None],
                evaluated=platform,
                now=now,
                settings=settings,
                report=report,
            )
            await db.commit()
    except Exception:
        log.exception("alerts.platform_failed")
        failed.append("platform")

    for event in events:
        try:
            await _evaluate_event(
                database, event, live, traffic, tokens,
                now=now, settings=settings, matrix=matrix, db_limit=db_limit, report=report,
            )  # fmt: skip
        except Exception:
            # One event's failure (a bad row, a timeout) must not keep the others' alerts back.
            log.exception("alerts.event_failed", event_id=str(event.id))
            failed.append(str(event.id))
            continue
        report.events += 1

    try:
        await _clear_out_of_scope(database, {e.id for e in events}, now, report)
    except Exception:
        log.exception("alerts.clear_failed")
        failed.append("out_of_scope")
    log.info(
        "alerts.evaluated",
        events=report.events,
        fired=len(report.fired),
        sent=report.sent,
        sent_late=report.sent_late,
        suppressed=report.suppressed,
        cleared=report.cleared,
        failed=len(failed),
    )
    if failed:
        raise AlertEvaluationError(f"alerts could not be evaluated for {len(failed)} scope(s)")
    return report


async def _evaluate_event(
    database: Database,
    event: Event,
    live: set[uuid.UUID],
    traffic: dict[uuid.UUID, EventTraffic],
    tokens: dict[uuid.UUID, list[TokenFacts]],
    *,
    now: datetime,
    settings: AlertSettings,
    matrix: DeviceMatrix,
    db_limit: int,
    report: EvaluationReport,
) -> None:
    conditions: list[Condition] = []
    team_window = _team_window(event, now, settings)
    async with database.session() as db:
        if team_window:
            overview = await event_overview(
                db, event, matrix, now=now, default_db_limit_mb=db_limit
            )
            for team in overview.teams:
                conditions += team_conditions(team, settings)
        if event.id in live:
            gateway = gateway_condition(traffic.get(event.id, EventTraffic()), settings)
            if gateway is not None:
                conditions.append(gateway)
            for t in tokens.get(event.id, []):
                conditions += token_conditions(t, settings)
        # Outside its team window an event's team alerts are cleared; outside its live window
        # the live rules simply don't hold, so theirs clear too.
        await apply(
            db, event.id, conditions, evaluated=EVENT_KINDS, now=now, settings=settings,
            report=report,
        )  # fmt: skip
        await db.commit()


async def _clear_out_of_scope(
    database: Database, evaluated: set[uuid.UUID], now: datetime, report: EvaluationReport
) -> None:
    """Clear what still fires for events no longer evaluated (ended long ago, or moved)."""
    async with database.session() as db:
        query = select(AlertState).where(
            AlertState.firing.is_(True), AlertState.event_id.is_not(None)
        )
        if evaluated:
            query = query.where(AlertState.event_id.not_in(evaluated))
        for state in (await db.scalars(query.with_for_update(skip_locked=True))).all():
            await _clear(db, state, now, report)
        await db.commit()
