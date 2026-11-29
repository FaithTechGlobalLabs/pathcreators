"""Create a team's AI quota from its event's defaults (PROV-01c, EVT-01, D-06).

``ensure_team_quota`` is the reconciler behind the ``team.approved`` subscriber and the
worker's sweep. It is idempotent and re-checks state:

* the team must still be **approved** when it runs (a retried ``team.approved`` can arrive
  after a ``team.rejected``): otherwise nothing is created;
* an existing quota is left exactly as it is, so a manager's change is never overwritten;
* the insert is ``ON CONFLICT DO NOTHING``, so two runs at once create one row.

Defaults, from the event (``default_quotas``, ``spend_cap_usd``) and ``QuotaSettings``:

====================  ==============================================================
``budget_micros``     spend cap minus the team's fixed costs, never below its usage (E13.S3,
                      ``spend.costs``), in micro-dollars
``token_limit``       the event's ``quota_ai_tokens``
``request_limit``     the event's ``quota_ai_requests``
rate, burst, cap      ``quota_rate_per_minute``, ``quota_burst``, ``quota_max_concurrent``
====================  ==============================================================
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.gateway.quota.models import AI, USD_MICROS, TeamQuota
from pathcreators.gateway.quota.settings import QuotaSettings
from pathcreators.settings import get_settings
from pathcreators.spend.costs import apply_ai_budgets, team_ai_budget_micros


async def default_budget_micros(db: AsyncSession, event: Event, team_id: uuid.UUID) -> int:
    """The AI budget a team starts from: the cap minus its own fixed costs (E13.S3, COST-01)."""
    return await team_ai_budget_micros(db, event, team_id)


async def ai_quota_of(db: AsyncSession, team_id: uuid.UUID) -> TeamQuota | None:
    return (
        await db.execute(
            select(TeamQuota).where(TeamQuota.team_id == team_id, TeamQuota.service == AI)
        )
    ).scalar_one_or_none()


async def ensure_team_quota(
    db: AsyncSession, team_id: uuid.UUID, *, settings: QuotaSettings | None = None
) -> TeamQuota | None:
    """The team's AI quota, created from the event defaults if it has none. ``None`` when the
    team doesn't exist or isn't approved. Never commits (the caller's transaction does)."""
    settings = settings or get_settings(QuotaSettings)
    team = await db.get(Team, team_id)
    if team is None or team.status != TeamStatus.APPROVED.value:
        return None
    existing = await ai_quota_of(db, team_id)
    if existing is not None:
        return existing
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - foreign key
        return None
    values = {
        "id": uuid.uuid4(),
        "team_id": team.id,
        "event_id": event.id,
        "service": AI,
        "unit": USD_MICROS,
        "budget_micros": await default_budget_micros(db, event, team.id),
        "token_limit": event.quota_ai_tokens,
        "request_limit": event.quota_ai_requests,
        "rate_per_minute": settings.quota_rate_per_minute,
        "burst": settings.quota_burst,
        "max_concurrent": settings.quota_max_concurrent,
        "source": "event_defaults",
    }
    # Not audited: it follows from the approval, which is (and the outbox records which
    # subscriber ran). Manual changes are audited (``cli.py``: ``quota.changed``).
    await db.execute(
        insert(TeamQuota)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["team_id", "service"])
    )
    return await ai_quota_of(db, team_id)


async def teams_missing_quota(db: AsyncSession, *, limit: int = 500) -> list[uuid.UUID]:
    """Approved teams without an AI quota (the sweep's work list)."""
    rows = await db.execute(
        select(Team.id)
        .outerjoin(TeamQuota, (TeamQuota.team_id == Team.id) & (TeamQuota.service == AI))
        .where(Team.status == TeamStatus.APPROVED.value, TeamQuota.id.is_(None))
        .limit(limit)
    )
    return list(rows.scalars())


async def rederive_event_quotas(
    db: AsyncSession, event_id: uuid.UUID, *, settings: QuotaSettings | None = None
) -> int:
    """After the event's defaults or spend cap changed: bring every team quota that still
    follows the defaults (``source='event_defaults'``) in line. Quotas a person changed
    (``source='manual'``) are never touched. Idempotent; never commits. Returns the rows
    changed."""
    settings = settings or get_settings(QuotaSettings)
    event = await db.get(Event, event_id)
    if event is None:
        return 0
    result = await db.execute(
        update(TeamQuota)
        .where(
            TeamQuota.event_id == event_id,
            TeamQuota.service == AI,
            TeamQuota.source == "event_defaults",
        )
        .values(
            token_limit=event.quota_ai_tokens,
            request_limit=event.quota_ai_requests,
        )
        .returning(TeamQuota.id)
    )
    changed = len(result.all())
    await apply_ai_budgets(db, event)  # per team (its own fixed costs), never below its usage
    return changed
