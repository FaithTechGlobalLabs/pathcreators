"""How many teams and people an event has, and what needs a manager now (X-10).

The events list and the event page show, per event: teams in each status, how many people are
on a team that is taking part, and the two "needs you" counts the console and the event page
share: teams waiting for approval and help requests nobody has resolved yet.

``event_counts`` answers for any number of events in two statements (teams with their members,
then help requests), so the list costs the same for one event or fifty. Only managers of an
event see these (``EventOut`` is a manager's view); participants never get them.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.help.models import HelpRequest, HelpStatus

TAKING_PART = frozenset({TeamStatus.PENDING.value, TeamStatus.APPROVED.value})
"""Teams whose people count as coming: registered and not turned down or withdrawn."""


@dataclass
class EventCounts:
    teams: dict[str, int] = field(default_factory=lambda: {s.value: 0 for s in TeamStatus})
    """Teams per status (every status present, 0 when none)."""
    members: int = 0
    """People on a pending or approved team."""
    builders: int = 0
    """Of those, the ones who build with Claude Code."""
    help_open: int = 0
    """Help requests nobody has picked up yet."""
    help_in_progress: int = 0
    """Help requests a manager is on."""


async def event_counts(
    db: AsyncSession, event_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, EventCounts]:
    """Counts for each of ``event_ids`` (an entry for every id, zeros when it has nothing)."""
    out = {event_id: EventCounts() for event_id in event_ids}
    if not out:
        return out
    ids = list(out)
    team_rows = await db.execute(
        select(
            Team.event_id,
            Team.status,
            func.count(func.distinct(Team.id)),
            func.count(Membership.id),
            func.count(Membership.id).filter(Membership.is_builder.is_(True)),
        )
        .outerjoin(Membership, Membership.team_id == Team.id)
        .where(Team.event_id.in_(ids))
        .group_by(Team.event_id, Team.status)
    )
    for event_id, status, teams, members, builders in team_rows.all():
        counts = out[event_id]
        counts.teams[status] = int(teams)
        if status in TAKING_PART:
            counts.members += int(members)
            counts.builders += int(builders)
    help_rows = await db.execute(
        select(HelpRequest.event_id, HelpRequest.status, func.count(HelpRequest.id))
        .where(
            HelpRequest.event_id.in_(ids),
            HelpRequest.status.in_([HelpStatus.OPEN.value, HelpStatus.IN_PROGRESS.value]),
        )
        .group_by(HelpRequest.event_id, HelpRequest.status)
    )
    for event_id, status, count in help_rows.all():
        if status == HelpStatus.OPEN.value:
            out[event_id].help_open = int(count)
        else:
            out[event_id].help_in_progress = int(count)
    return out
