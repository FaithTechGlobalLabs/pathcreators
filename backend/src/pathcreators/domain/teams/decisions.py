"""The parts of approval that registration needs too (``service.register_team``): counting
approved teams, auto-approval and the domain-event payload. The manager's side is
``approval.py``, which explains the rules."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team, TeamStatus

AUTO_APPROVE_ACTOR = "auto-approve"
"""The audit log's system actor for teams approved on registration."""


class Mode(StrEnum):
    MANUAL = "manual"
    AUTO = "auto"


async def approved_count(
    db: AsyncSession, event_id: uuid.UUID, *, excluding: uuid.UUID | None = None
) -> int:
    query = (
        select(func.count())
        .select_from(Team)
        .where(Team.event_id == event_id, Team.status == TeamStatus.APPROVED.value)
    )
    if excluding is not None:
        query = query.where(Team.id != excluding)
    return int(await db.scalar(query) or 0)


async def roster(db: AsyncSession, team_id: uuid.UUID) -> dict[str, list[uuid.UUID]]:
    """The team's people right now, for event payloads: every member, and the builders."""
    rows = (
        await db.execute(
            select(Membership.user_id, Membership.is_builder)
            .where(Membership.team_id == team_id)
            .order_by(Membership.joined_at, Membership.user_id)
        )
    ).all()
    return {
        "member_user_ids": [user_id for user_id, _ in rows],
        "builder_user_ids": [user_id for user_id, is_builder in rows if is_builder],
    }


async def emit_team_event(
    db: AsyncSession, type_: str, team: Team, payload: dict[str, Any]
) -> None:
    """A ``team.*`` domain event, ordered per team (aggregate ``("team", team.id)``). Every
    payload carries ``team_id``, ``event_id`` and the team's ``team_status`` at that moment."""
    await outbox.emit(
        db,
        type_,
        payload={"team_id": team.id, "event_id": team.event_id, "team_status": team.status}
        | payload,
        aggregate=("team", team.id),
        event_id=team.event_id,
        team_id=team.id,
    )


async def emit_decision(
    db: AsyncSession, team: Team, previous: str, mode: Mode, by: uuid.UUID | None
) -> None:
    """``team.approved`` / ``team.rejected`` with a snapshot of the team's people, so a
    subscriber can grant or revoke from the event alone (``approval.py``)."""
    await db.flush()
    await emit_team_event(
        db,
        f"team.{team.status}",
        team,
        {
            "previous_status": previous,
            "mode": mode,
            "decided_by_user_id": by,
            **await roster(db, team.id),
        },
    )


async def auto_approve(db: AsyncSession, team: Team, event: Event, *, now: datetime) -> bool:
    """At registration, with the event row locked: approve ``team`` if the event approves
    teams automatically and fewer than ``max_teams`` are approved. Returns whether it did.
    Audited as the system actor ``auto-approve``. Does not commit."""
    if not event.auto_approve_teams:
        return False
    if await approved_count(db, event.id, excluding=team.id) >= event.max_teams:
        return False
    previous = team.status
    team.status = TeamStatus.APPROVED.value
    team.decided_at = now
    team.decided_by_user_id = None
    team.decision_reason = None
    await audit.record(
        db,
        actor=audit.Actor.system(AUTO_APPROVE_ACTOR),
        action="team.approved",
        target_type="team",
        target_id=team.id,
        event_id=team.event_id,
        team_id=team.id,
        details={"previous_status": previous, "mode": Mode.AUTO},
    )
    await emit_decision(db, team, previous, Mode.AUTO, None)
    await db.flush()
    return True
