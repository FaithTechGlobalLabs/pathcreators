"""What the team page shows about a team's board, in words a participant understands (NFR-08).

Links are included only when the board is ready. Whoever calls ``board_view`` has already
checked that the person is on the team or manages its event (BRN-02: no other team sees ids or
links).
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from pathcreators.domain.boards.models import BoardMode, BoardState, TeamBoard
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.integrations.miro import MiroSettings
from pathcreators.settings import get_settings

BoardStatus = Literal[
    "waiting_for_approval", "preparing", "ready", "not_set_up", "failed", "closed"
]

MESSAGES: dict[str, str] = {
    "waiting_for_approval": (
        "Your team's Miro board appears here once an event manager approves the team."
    ),
    "preparing": "We're making your team's Miro board. It usually takes a few seconds.",
    "ready": "Everyone on your team can open and edit this board. No Miro account needed.",
    "not_set_up": (
        "Miro boards aren't switched on yet. Your event manager can ask a FaithTech admin to "
        "set them up."
    ),
    "failed": (
        "We couldn't make your team's Miro board. Let your event manager know, so a FaithTech "
        "admin can try again."
    ),
    "closed": "This board is closed because the team was withdrawn or not approved.",
}


class TeamBoardOut(BaseModel):
    team_id: uuid.UUID
    status: BoardStatus = Field(description="Where the team's board stands")
    mode: Literal["board_per_team", "frame_per_team"] = Field(
        description="The team's own board, or its frame on the event's shared board (ADR-007). "
        "With `frame_per_team`, every team can see and edit every other team's frame"
    )
    message: str = Field(description="What it means, in plain words")
    view_link: str | None = Field(
        default=None, description="Open in Miro (https://miro.com/...); only when ready"
    )
    embed_url: str | None = Field(
        default=None, description="Miro Live Embed URL for the iframe; only when ready"
    )
    can_replace: bool = Field(
        default=False,
        description="The person may ask for a new board link (the team leader, board mode, ready)",
    )
    problem: str | None = Field(
        default=None,
        description="Why the board failed, for the team's event managers only (never a secret)",
    )


def _status(team: Team, row: TeamBoard | None) -> BoardStatus:
    if team.status in (TeamStatus.WITHDRAWN.value, TeamStatus.REJECTED.value):
        return "closed"
    if team.status != TeamStatus.APPROVED.value:
        return "waiting_for_approval"
    if row is None or row.state in (BoardState.ARCHIVED.value, BoardState.ARCHIVE_FAILED.value):
        return "preparing"  # approved (again): the outbox is on it
    if row.state == BoardState.READY.value:
        return "ready"
    if row.state == BoardState.NOT_CONFIGURED.value:
        return "not_set_up"
    return "failed"


def board_view(
    team: Team, event: Event, row: TeamBoard | None, *, organiser: bool, leader: bool = False
) -> TeamBoardOut:
    status = _status(team, row)
    frame = (
        row.mode == BoardMode.FRAME.value
        if row is not None
        else event.miro_mode == "frame_per_team" and get_settings(MiroSettings).frame_mode_allowed
    )
    ready = status == "ready" and row is not None
    return TeamBoardOut(
        team_id=team.id,
        status=status,
        mode="frame_per_team" if frame else "board_per_team",
        message=MESSAGES[status],
        view_link=row.view_link if ready and row else None,
        embed_url=row.embed_url if ready and row else None,
        can_replace=ready and leader and not frame,
        problem=row.last_error if organiser and row is not None and status != "ready" else None,
    )
