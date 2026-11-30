"""The cost model applied to events and teams: prices from the database, quantities from what
each team is provisioned with, over its real lifetime (COST-01, D-06).

* Prices: ``load_prices`` (today's: stored over the estimated defaults) and ``event_prices``
  (an event's: frozen once its AI access has opened, ``SpendEventPrices``).
* ``provisioned_footprint``: what every team gets, from the same settings the orchestrator
  provisions with (the namespace ResourceQuota, ``TeamNamespaceSettings``; the database size
  limit, ``TeamsDatabaseSettings``), so the model can't drift from what is really created. An
  operator override that would let a team create billable resources is refused
  (``check_namespace_quota``, COST-02).
* ``lifetime``: hosting from set-up (``spend_provisioning_lead_hours`` before AI access opens,
  or the team's approval if earlier) until the app is removed after the event; the database
  until it is deleted (D-10, ``ClosePolicySettings``); builds while AI access is open.
* Event setup (``domain/events/service.py``, ``window.py``) refuses a cap that doesn't cover a
  team's fixed costs plus the minimum AI budget (``cap_shortfall``).
* ``max_ai_budget_micros(db, event, team_id)``: **the most AI a team may be given**, the cap
  minus *its* fixed costs (its own database limit and approval time). Team quotas on the
  event's defaults start from it (``gateway/quota/provision.py``), manual budgets above it are
  refused, and the gateway clamps to it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.close_policy.settings import ClosePolicySettings
from pathcreators.domain.events.models import Event
from pathcreators.integrations.kubernetes.team_namespace import TeamNamespaceSettings
from pathcreators.integrations.teams_database.admin import STOP
from pathcreators.integrations.teams_database.settings import TeamsDatabaseSettings
from pathcreators.settings import get_settings
from pathcreators.spend.model import (
    CATALOGUE,
    GIB,
    FixedCosts,
    Lifetime,
    TeamFootprint,
    ai_budget_micros,
    check_cap,
    fixed_costs,
    quantity,
    shortfall_micros,
)
from pathcreators.spend.models import SpendEventPrices, SpendPrice
from pathcreators.spend.settings import SpendSettings

MIB = Decimal(2) ** 20
MUST_BE_ZERO = ("services.loadbalancers", "services.nodeports", "persistentvolumeclaims")
"""Billed outside the node pool (a cloud load balancer, a public port, a volume): a team
namespace may never have any."""
MUST_BE_SET = ("requests.cpu", "requests.memory")
"""What the hosting estimate counts: without them a team's compute is unbounded."""


class EventLike(Protocol):
    """The event fields the model needs (an ``Event`` or an ``EventDraft``)."""

    @property
    def window_opens_at(self) -> datetime: ...
    @property
    def window_closes_at(self) -> datetime: ...
    @property
    def quota_design_requests(self) -> int: ...
    @property
    def spend_cap_usd(self) -> int: ...


class NamespaceQuotaError(ValueError):
    """The team namespace quota would let a team create billable resources (COST-02)."""


# --- prices ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredPrice:
    value: Decimal
    confirmed: bool
    note: str | None


async def stored_prices(db: AsyncSession) -> dict[str, StoredPrice]:
    """The prices someone set (keys no longer in the catalogue are ignored)."""
    known = {spec.key for spec in CATALOGUE}
    rows = (await db.execute(select(SpendPrice))).scalars()
    return {
        r.key: StoredPrice(Decimal(r.value), r.confirmed, r.note) for r in rows if r.key in known
    }


def prices_from(stored: Mapping[str, StoredPrice]) -> dict[str, Decimal]:
    """Every price the model uses: the stored ones, else the estimated defaults."""
    return {
        spec.key: stored[spec.key].value if spec.key in stored else spec.default
        for spec in CATALOGUE
    }


async def load_prices(db: AsyncSession) -> dict[str, Decimal]:
    """Today's prices."""
    return prices_from(await stored_prices(db))


def _thawed(frozen: Mapping[str, str], today: Mapping[str, Decimal]) -> dict[str, Decimal]:
    # A key added to the catalogue after the freeze takes today's value.
    return {key: Decimal(frozen[key]) if key in frozen else value for key, value in today.items()}


async def frozen_prices(
    db: AsyncSession, event_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, str]]:
    if not event_ids:
        return {}
    rows = await db.execute(
        select(SpendEventPrices.event_id, SpendEventPrices.prices).where(
            SpendEventPrices.event_id.in_(event_ids)
        )
    )
    return {row[0]: row[1] for row in rows.all()}


async def event_prices(
    db: AsyncSession, event_id: uuid.UUID | None, today: Mapping[str, Decimal] | None = None
) -> dict[str, Decimal]:
    """The prices ``event_id``'s teams are costed at: frozen once its AI access opened and a
    price changed since; otherwise today's."""
    today = today if today is not None else await load_prices(db)
    if event_id is None:
        return dict(today)
    frozen = (await frozen_prices(db, [event_id])).get(event_id)
    return _thawed(frozen, today) if frozen else dict(today)


async def prices_of_events(
    db: AsyncSession, event_ids: list[uuid.UUID], today: Mapping[str, Decimal]
) -> dict[uuid.UUID, dict[str, Decimal]]:
    frozen = await frozen_prices(db, event_ids)
    return {i: _thawed(frozen[i], today) if i in frozen else dict(today) for i in event_ids}


# --- what a team gets, and for how long --------------------------------------------------


def check_namespace_quota(quota: Mapping[str, str]) -> list[str]:
    """Why ``quota`` (``team_namespace_quota``) would let a team cost more than the model
    counts, or nothing (COST-02)."""
    problems = []
    for key in MUST_BE_ZERO:
        try:
            zero = key in quota and quantity(quota[key]) == 0
        except ValueError:
            zero = False
        if not zero:
            problems.append(f'{key} must be "0" (it is billed outside the node pool)')
    for key in MUST_BE_SET:
        try:
            ok = key in quota and quantity(quota[key]) > 0
        except ValueError:
            ok = False
        if not ok:
            problems.append(f"{key} must be set (the hosting estimate counts it)")
    return problems


def provisioned_footprint(database_limit_mb: int | None = None) -> TeamFootprint:
    """What a team is provisioned with. ``database_limit_mb`` is a team's own limit, if it
    has one (``team_environments.database_size_limit_mb``). Raises ``NamespaceQuotaError``
    for an override that breaks COST-02."""
    quota = get_settings(TeamNamespaceSettings).team_namespace_quota
    problems = check_namespace_quota(quota)
    if problems:
        raise NamespaceQuotaError(
            "PATHCREATORS_TEAM_NAMESPACE_QUOTA would let teams create billable resources: "
            + "; ".join(problems)
        )
    limit = database_limit_mb or get_settings(TeamsDatabaseSettings).teams_database_size_limit_mb
    return TeamFootprint(
        cpu=quantity(quota["requests.cpu"]),
        memory_gib=quantity(quota["requests.memory"]) / GIB,
        database_gib=database_gib(limit),
    )


def database_gib(limit_mb: int) -> Decimal:
    """The most a team's database can hold: its limit up to the hard stop (120 %)."""
    return Decimal(limit_mb) * MIB * Decimal(str(STOP)) / GIB


def _hours(delta: timedelta) -> float:
    return max(0.0, delta.total_seconds() / 3600)


def lifetime(event: EventLike, *, provisioned_at: datetime | None = None) -> Lifetime:
    """From set-up to teardown. Set-up is ``spend_provisioning_lead_hours`` before AI access
    opens, or ``provisioned_at`` (the team's approval) if that was earlier. Teardown is the
    keep period after the event ended: its ``ends_at``, or the AI window's close if that is
    later, the same start E13.S2's close timers count from
    (``orchestrator.framework.close.period_start``)."""
    lead = get_settings(SpendSettings).spend_provisioning_lead_hours
    keep = get_settings(ClosePolicySettings)
    start = event.window_opens_at - timedelta(hours=lead)
    if provisioned_at is not None and provisioned_at < start:
        start = provisioned_at
    ends_at: datetime | None = getattr(event, "ends_at", None)
    close = max(event.window_closes_at, ends_at or event.window_closes_at)
    return Lifetime(
        hosting_hours=_hours(close + timedelta(days=keep.close_policy_app_keep_days) - start),
        database_hours=_hours(close + timedelta(days=keep.close_policy_database_keep_days) - start),
        ai_window_hours=_hours(event.window_closes_at - event.window_opens_at),
    )


def fixed_costs_of(
    event: EventLike,
    prices: Mapping[str, Decimal],
    *,
    database_limit_mb: int | None = None,
    provisioned_at: datetime | None = None,
) -> FixedCosts:
    """One team's fixed costs for ``event`` (the event's setup estimate when the team's own
    database limit and approval time aren't given)."""
    return fixed_costs(
        prices,
        provisioned_footprint(database_limit_mb),
        lifetime(event, provisioned_at=provisioned_at),
        design_requests=event.quota_design_requests,
        ci_setup_minutes=get_settings(SpendSettings).spend_ci_setup_minutes,
    )


# --- event setup ------------------------------------------------------------------------------


def min_ai_budget_usd() -> int:
    return get_settings(SpendSettings).spend_min_ai_budget_usd


def cap_shortfall(event: EventLike, prices: Mapping[str, Decimal]) -> int:
    """Micro-dollars the cap falls short of a team's fixed costs plus the minimum AI budget."""
    return shortfall_micros(event.spend_cap_usd, fixed_costs_of(event, prices), min_ai_budget_usd())


def cap_problem_with(event: EventLike, prices: Mapping[str, Decimal]) -> str | None:
    return check_cap(event.spend_cap_usd, fixed_costs_of(event, prices), min_ai_budget_usd())


# --- one team -----------------------------------------------------------------------------


@dataclass(frozen=True)
class TeamFacts:
    approved_at: datetime | None
    database_limit_mb: int | None


async def teams_facts(db: AsyncSession, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, TeamFacts]:
    """Each team's approval time and own database limit, in one statement."""
    from pathcreators.domain.teams.models import Team
    from pathcreators.orchestrator.state.models import TeamEnvironment

    if not team_ids:
        return {}
    rows = await db.execute(
        select(Team.id, Team.decided_at, TeamEnvironment.database_size_limit_mb)
        .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
        .where(Team.id.in_(team_ids))
    )
    return {team_id: TeamFacts(at, limit) for team_id, at, limit in rows.all()}


async def team_facts(db: AsyncSession, team_id: uuid.UUID) -> TeamFacts:
    return (await teams_facts(db, [team_id])).get(team_id, TeamFacts(None, None))


def team_fixed_costs(
    event: EventLike, prices: Mapping[str, Decimal], facts: TeamFacts
) -> FixedCosts:
    return fixed_costs_of(
        event,
        prices,
        database_limit_mb=facts.database_limit_mb,
        provisioned_at=facts.approved_at,
    )


async def max_ai_budget_micros(db: AsyncSession, event: Event, team_id: uuid.UUID) -> int:
    """The most AI budget ``team_id`` may have (micro-dollars): the event's spend cap minus the
    team's own fixed costs, at the event's prices. Never negative.

    For the gateway's clamp, quota provisioning, and refusing manual budgets above it (the
    quota CLI; the console's quota action, E12.S2)."""
    prices = await event_prices(db, event.id)
    fixed = team_fixed_costs(event, prices, await team_facts(db, team_id))
    return ai_budget_micros(event.spend_cap_usd, fixed)


async def team_ai_budget_micros(
    db: AsyncSession, event: Event, team_id: uuid.UUID, *, used_micros: int = 0
) -> int:
    """The AI budget a team quota on the event's defaults gets: ``max_ai_budget_micros``,
    never lowered below what the team has already used."""
    return max(await max_ai_budget_micros(db, event, team_id), used_micros)


async def apply_ai_budgets(db: AsyncSession, event: Event) -> int:
    """Set every team quota of ``event`` still on its defaults to its ``max_ai_budget_micros``,
    never below what the team has used. Quotas a person changed are left alone. Never commits;
    returns the rows changed. Three statements whatever the number of teams."""
    from pathcreators.gateway.quota.models import AI, TeamQuota

    quotas = list(
        (
            await db.execute(
                select(TeamQuota).where(
                    TeamQuota.event_id == event.id,
                    TeamQuota.service == AI,
                    TeamQuota.source == "event_defaults",
                )
            )
        ).scalars()
    )
    if not quotas:
        return 0
    prices = await event_prices(db, event.id)
    facts = await teams_facts(db, [q.team_id for q in quotas])
    changed = 0
    for quota in quotas:
        fixed = team_fixed_costs(event, prices, facts.get(quota.team_id, TeamFacts(None, None)))
        budget = max(ai_budget_micros(event.spend_cap_usd, fixed), quota.used_micros)
        if budget != quota.budget_micros:
            quota.budget_micros = budget
            changed += 1
    return changed


async def spend_problem(
    db: AsyncSession,
    draft: EventLike,
    *,
    event_id: uuid.UUID | None = None,
    previous: EventLike | None = None,
) -> str | None:
    """Why ``draft``'s cap is too low, or ``None``. For a change (``previous``), only when it
    makes things worse: a change that lowers the shortfall of an event already over is fine."""
    prices = await event_prices(db, event_id)
    shortfall = cap_shortfall(draft, prices)
    if shortfall <= 0:
        return None
    if previous is not None and shortfall <= cap_shortfall(previous, prices):
        return None
    return cap_problem_with(draft, prices)


async def max_ai_budgets_micros(
    db: AsyncSession, event: Event, team_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """``max_ai_budget_micros`` for many teams of one event, in three statements whatever their
    number (the console overview, the AI usage views)."""
    if not team_ids:
        return {}
    prices = await event_prices(db, event.id)
    facts = await teams_facts(db, team_ids)
    return {
        team_id: ai_budget_micros(
            event.spend_cap_usd,
            team_fixed_costs(event, prices, facts.get(team_id, TeamFacts(None, None))),
        )
        for team_id in team_ids
    }
