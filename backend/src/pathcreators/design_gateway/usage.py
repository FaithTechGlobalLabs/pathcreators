"""Design usage for people: the team page, the console overview's design column (OPS-01,
DES-04) and the spend model.

Numbers come from the gateway's batched counts (``gateway/metering/design.py``), seconds
behind the live counters. A team's limit is its event's ``quota_design_requests`` (EVT-01).

* ``usage_view``: one team, in plain words (``status`` follows the AI usage view: ``ok``,
  ``near_limit`` at 80 %, ``reached``, ``not_set_up`` for a team that isn't approved).
* ``overview_provider``: what ``console_overview.design.set_design_usage_provider`` takes:
  one batched read per event. Registered by ``api/design_usage.py`` when the API starts.
* Spend (E13.S3's design slot, ``design_usd_per_request x quota_design_requests``): a team is
  costed at its quota, the most it can use; ``event_requests_used`` gives the actual count.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_overview.schemas import OverviewAIUsageOut
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.gateway.metering.design import TeamDesignUsage, event_team_usage
from pathcreators.gateway.quota.views import NEAR_LIMIT_PERCENT, Status


class TeamDesignUsageOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    status: Status = Field(
        description="ok; near_limit (80 % or more); reached (design searches paused); "
        "not_set_up (the team isn't approved)"
    )
    percent_used: int = Field(ge=0, le=100)
    searches_used: int
    searches_limit: int = Field(description="Design searches per team for the event (EVT-01)")
    searches_refused: int = Field(description="Searches turned away by the quota or a limit")
    last_used_at: datetime | None
    message: str = Field(description="One plain sentence for the team page and the CLI")


class EventDesignUsageOut(BaseModel):
    event_id: uuid.UUID
    teams: list[TeamDesignUsageOut]


def usage_view(team: Team, event: Event, usage: TeamDesignUsage | None) -> TeamDesignUsageOut:
    limit = event.quota_design_requests
    used = usage.requests if usage else 0
    refused = usage.refused if usage else 0
    if team.status != TeamStatus.APPROVED.value:
        status: Status = "not_set_up"
        percent = 0
        message = "Design inspiration opens when the team is approved."
    else:
        share = used * 100 / limit if limit > 0 else 100.0
        percent = min(100, int(share))
        status = (
            "reached" if share >= 100 else "near_limit" if share >= NEAR_LIMIT_PERCENT else "ok"
        )
        if limit == 0:
            message = "This event gives teams no design searches."
        elif status == "reached":
            message = (
                f"Your team has used all {limit} design searches. Ask an organiser at the help "
                "desk if you need more."
            )
        else:
            message = f"Your team has used {used} of its {limit} design searches."
    return TeamDesignUsageOut(
        team_id=team.id,
        team_name=team.name,
        event_id=event.id,
        status=status,
        percent_used=percent,
        searches_used=used,
        searches_limit=limit,
        searches_refused=refused,
        last_used_at=usage.last_used_at if usage else None,
        message=message,
    )


async def event_views(
    db: AsyncSession, event: Event, teams: Sequence[Team]
) -> list[TeamDesignUsageOut]:
    usage = await event_team_usage(db, event.id)
    return [usage_view(team, event, usage.get(team.id)) for team in teams]


async def overview_provider(
    db: AsyncSession, event: Event, teams: Sequence[Team]
) -> Mapping[uuid.UUID, OverviewAIUsageOut]:
    """The console overview's design column: the share of each team's design searches used.
    The overview's usage shape is the AI one, so money fields are 0 (Mobbin is licensed per
    seat, ADR-003) and ``limiting`` is ``requests``."""
    return {
        view.team_id: OverviewAIUsageOut(
            status=view.status,
            percent_used=view.percent_used,
            limiting="requests" if view.status != "not_set_up" else None,
            used_usd=0.0,
            budget_usd=0.0,
            spend_cap_usd=event.spend_cap_usd,
        )
        for view in await event_views(db, event, teams)
    }
