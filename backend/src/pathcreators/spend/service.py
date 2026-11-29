"""Read and change the cost model's prices, and estimate what an event's teams cost (COST-01,
COST-03).

* ``list_prices`` / ``set_price``: prices as data. A change is audited (``spend.price_set``).
  **Budgets follow a price change only before AI access opens** (coordinator decision): events
  already open (or ended) get their prices frozen first (``SpendEventPrices``), so their team
  budgets and estimates never move with a later price. Team quotas on the defaults of events not
  yet open are re-derived at once, never below what a team has used. The answer lists what
  changed, and ``dry_run`` callers roll it back.
* ``event_summary``: one team's fixed costs and AI budget for an event (on every event answer).
* ``event_spend``: the console's breakdown, per approved team and for the whole event: AI is
  actual (the gateway's usage totals in ``team_quotas``), design is null until the design
  gateway exists (E10), hosting, database and CI are estimates from set-up to teardown.

Functions here never commit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.integrations.teams_database.settings import TeamsDatabaseSettings
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.settings import get_settings
from pathcreators.spend.costs import (
    StoredPrice,
    TeamFacts,
    apply_ai_budgets,
    cap_shortfall,
    event_prices,
    fixed_costs_of,
    frozen_prices,
    lifetime,
    min_ai_budget_usd,
    prices_from,
    prices_of_events,
    stored_prices,
    team_fixed_costs,
)
from pathcreators.spend.model import CATALOGUE, SPECS, ai_budget_micros, check_precision
from pathcreators.spend.models import NOTE_MAX_LENGTH, SpendEventPrices, SpendPrice
from pathcreators.spend.schemas import (
    EventSpendOut,
    EventSpendSummaryOut,
    SpendEventImpactOut,
    SpendPriceOut,
    SpendTeamBudgetChangeOut,
    SpendTotalsOut,
    TeamSpendOut,
    dollars,
    micros_usd,
)


class UnknownPriceError(LookupError):
    pass


def prices_out(
    stored: dict[str, StoredPrice], values: dict[str, Decimal] | None = None
) -> list[SpendPriceOut]:
    """The catalogue with ``values`` (today's when ``None``). A value is confirmed only when it
    is the stored, confirmed one."""
    out = []
    for spec in CATALOGUE:
        mine = stored.get(spec.key)
        value = values[spec.key] if values is not None else (mine.value if mine else spec.default)
        confirmed = mine is not None and mine.confirmed and mine.value == value
        out.append(
            SpendPriceOut(
                key=spec.key,
                label=spec.label,
                unit=spec.unit,
                value=float(value),
                default=float(spec.default),
                estimate=not confirmed,
                changed=value != spec.default,
                source=spec.source,
                note=mine.note if mine and mine.value == value else None,
            )
        )
    return out


def any_estimate(prices: list[SpendPriceOut]) -> bool:
    return any(p.estimate for p in prices)


async def list_prices(db: AsyncSession) -> list[SpendPriceOut]:
    return prices_out(await stored_prices(db))


@dataclass(frozen=True)
class PriceChange:
    price: SpendPriceOut
    events: list[SpendEventImpactOut]
    """Events not yet open whose team budgets changed or whose cap no longer covers costs."""

    @property
    def events_over_cap(self) -> list[SpendEventImpactOut]:
        return [e for e in self.events if e.over_cap]


def validate_price(key: str, value: Decimal) -> None:
    """Raises ``UnknownPriceError``, or ``ValueError`` with words for a person."""
    spec = SPECS.get(key)
    if spec is None:
        raise UnknownPriceError(key)
    precision = check_precision(value)
    if precision:
        raise ValueError(precision)
    if value < 0 or value > spec.maximum:
        raise ValueError(f"Use a value between 0 and {spec.maximum:,} ({spec.unit}).")


async def _freeze_open_events(db: AsyncSession, now: datetime, prices: dict[str, Decimal]) -> None:
    """Events whose AI access has opened keep the prices in force now (before the change)."""
    opened = list(
        (await db.execute(select(Event.id).where(Event.window_opens_at <= now))).scalars()
    )
    if not opened:
        return
    snapshot = {k: str(v) for k, v in prices.items()}
    await db.execute(
        insert(SpendEventPrices)
        .values([{"event_id": i, "prices": snapshot} for i in opened])
        .on_conflict_do_nothing(index_elements=["event_id"])
    )


async def _upsert(
    db: AsyncSession, key: str, value: Decimal, confirmed: bool, note: str | None
) -> None:
    """Race-safe: two first saves of the same key at once can't both insert."""
    await db.execute(
        insert(SpendPrice)
        .values(key=key, value=value, confirmed=confirmed, note=note)
        .on_conflict_do_update(
            index_elements=["key"],
            set_={"value": value, "confirmed": confirmed, "note": note, "updated_at": func.now()},
        )
    )


async def set_price(
    db: AsyncSession,
    key: str,
    value: Decimal,
    *,
    confirmed: bool,
    note: str | None,
    actor: audit.Actor,
    now: datetime,
) -> PriceChange:
    """Set one price and re-derive the budgets of events not yet open. Raises
    ``UnknownPriceError`` or ``ValueError``. Roll back instead of committing for a dry run."""
    validate_price(key, value)
    note = " ".join(note.split())[:NOTE_MAX_LENGTH] if note else None
    before = prices_from(await stored_prices(db))
    await _freeze_open_events(db, now, before)
    await _upsert(db, key, value, confirmed, note)
    await audit.record(
        db,
        actor=actor,
        action="spend.price_set",
        target_type="spend_price",
        target_id=key,
        details={
            "key": key,
            "from": str(before[key]),
            "to": str(value),
            "confirmed": confirmed,
            "note_given": bool(note),
        },
    )
    stored = await stored_prices(db)
    today = prices_from(stored)
    upcoming = (
        (await db.execute(select(Event).where(Event.window_opens_at > now).order_by(Event.name)))
        .scalars()
        .all()
    )
    impacts: list[SpendEventImpactOut] = []
    for event in upcoming:
        rows = (
            await db.execute(
                select(TeamQuota, Team.name)
                .join(Team, Team.id == TeamQuota.team_id)
                .where(
                    TeamQuota.event_id == event.id,
                    TeamQuota.service == AI,
                    TeamQuota.source == "event_defaults",
                )
                .order_by(Team.name)
            )
        ).all()
        was = {quota.id: quota.budget_micros for quota, _ in rows}
        await apply_ai_budgets(db, event)
        teams = [
            SpendTeamBudgetChangeOut(
                team_id=quota.team_id,
                team_name=name,
                budget_from_usd=micros_usd(was[quota.id]),
                budget_to_usd=micros_usd(quota.budget_micros),
            )
            for quota, name in rows
            if quota.budget_micros != was[quota.id]
        ]
        over = cap_shortfall(event, today) > 0
        if teams or over:
            impacts.append(
                SpendEventImpactOut(id=event.id, name=event.name, over_cap=over, teams=teams)
            )
    await db.flush()
    price = next(p for p in prices_out(stored) if p.key == key)
    return PriceChange(price=price, events=impacts)


def summary_of(
    event: Event, prices: dict[str, Decimal], *, frozen: bool, estimate: bool
) -> EventSpendSummaryOut:
    return EventSpendSummaryOut.of(
        fixed_costs_of(event, prices),
        lifetime(event),
        spend_cap_usd=event.spend_cap_usd,
        min_ai_budget_usd=min_ai_budget_usd(),
        prices_frozen=frozen,
        estimate=estimate,
    )


async def event_summaries(
    db: AsyncSession, events: list[Event]
) -> dict[uuid.UUID, EventSpendSummaryOut]:
    """Each event's per-team fixed costs and AI budget, at its own prices. Three statements."""
    stored = await stored_prices(db)
    today = prices_from(stored)
    ids = [e.id for e in events]
    frozen = await frozen_prices(db, ids)
    prices = await prices_of_events(db, ids, today)
    return {
        e.id: summary_of(
            e,
            prices[e.id],
            frozen=e.id in frozen,
            estimate=any_estimate(prices_out(stored, prices[e.id])),
        )
        for e in events
    }


async def event_summary(db: AsyncSession, event: Event) -> EventSpendSummaryOut:
    return (await event_summaries(db, [event]))[event.id]


async def event_spend(db: AsyncSession, event: Event) -> EventSpendOut:
    stored = await stored_prices(db)
    prices = await event_prices(db, event.id, prices_from(stored))
    frozen = bool(await frozen_prices(db, [event.id]))
    price_list = prices_out(stored, prices)
    default_limit = get_settings(TeamsDatabaseSettings).teams_database_size_limit_mb
    rows = (
        await db.execute(
            select(Team, TeamQuota, TeamEnvironment.database_size_limit_mb)
            .outerjoin(TeamQuota, (TeamQuota.team_id == Team.id) & (TeamQuota.service == AI))
            .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
            .where(Team.event_id == event.id, Team.status == TeamStatus.APPROVED.value)
        )
    ).all()
    cap_micros = event.spend_cap_usd * MICROS_PER_USD
    teams: list[TeamSpendOut] = []
    for team, quota, own_limit in rows:
        fixed = team_fixed_costs(event, prices, TeamFacts(team.decided_at, own_limit))
        most = ai_budget_micros(event.spend_cap_usd, fixed)
        used = quota.used_micros if quota is not None else 0
        budget = min(quota.budget_micros, most) if quota is not None else most
        ceiling = budget + fixed.total_micros
        teams.append(
            TeamSpendOut(
                team_id=team.id,
                team_name=team.name,
                ai_usd=micros_usd(used),
                ai_budget_usd=micros_usd(budget),
                design_usd=None,
                hosting_usd=dollars(fixed.hosting),
                database_usd=dollars(fixed.database),
                ci_usd=dollars(fixed.ci),
                total_usd=dollars(used / MICROS_PER_USD + float(fixed.total - fixed.design)),
                ceiling_usd=micros_usd(ceiling),
                database_limit_mb=own_limit or default_limit,
                over_cap=fixed.total_micros > cap_micros,
            )
        )
    teams.sort(key=lambda t: (-t.total_usd, t.team_name))
    totals = SpendTotalsOut(
        ai_usd=dollars(sum(t.ai_usd for t in teams)),
        design_usd=None,
        hosting_usd=dollars(sum(t.hosting_usd for t in teams)),
        database_usd=dollars(sum(t.database_usd for t in teams)),
        ci_usd=dollars(sum(t.ci_usd for t in teams)),
        total_usd=dollars(sum(t.total_usd for t in teams)),
        ceiling_usd=dollars(sum(t.ceiling_usd for t in teams)),
    )
    return EventSpendOut(
        event_id=event.id,
        spend_cap_usd=event.spend_cap_usd,
        window_hours=round(lifetime(event).ai_window_hours, 2),
        max_teams=event.max_teams,
        budget_line_usd=event.max_teams * event.spend_cap_usd,
        teams=teams,
        totals=totals,
        summary=summary_of(event, prices, frozen=frozen, estimate=any_estimate(price_list)),
        estimate=any_estimate(price_list),
        prices=price_list,
    )
