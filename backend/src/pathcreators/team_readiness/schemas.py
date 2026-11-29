"""What the team page reads for its readiness checklist (E11.S1, TBX-05)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

ItemKey = Literal["intake", "github", "repository", "invite", "creator", "deploy"]
"""The checklist's items, in the order the page shows them. ``github``, ``invite`` and
``creator`` are for builders only."""

ItemStatus = Literal["done", "todo", "waiting", "problem"]
"""* ``done``: nothing more to do;
* ``todo``: the person asking can do it now;
* ``waiting``: someone or something else goes first (the reason says who or what);
* ``problem``: it went wrong and the person asking can put it right."""

Reason = Literal[
    # intake
    "complete",
    "not_started",
    "in_progress",
    # github
    "verified",
    "missing",
    "unverified",
    # repository (the repository stage)
    "ready",
    "not_approved",
    "waiting_for_environment",
    "can_create",
    "creating",
    "failed",
    # invite (the GitHub invitation status, plus two of our own)
    "accepted",
    "no_repository",
    "needs_github",
    "not_invited",
    "pending",
    "expired",
    "removed_on_github",
    "removing",
    "account_gone",
    "resend_limit",
    # creator
    "signed_in",
    "not_signed_in",
    # deploy
    "live",
    "deploying",
    "never_deployed",
    "no_address",
    # any item, once the event is over
    "event_ended",
]
"""Why an item has its status, for the page's words. Some reasons are shared between items
(``not_approved``, ``failed``)."""

Environment = Literal["not_approved", "waiting", "setting_up", "ready", "problem", "closed"]
"""The team's hosting space and database:

* ``not_approved``: nothing is set up before the team is approved;
* ``waiting``: approved, setting up hasn't started;
* ``setting_up``: being set up now;
* ``ready``: set up (whether or not the repository exists yet);
* ``problem``: setting up gave up; the event's managers see it on their console;
* ``closed``: the event is over, or the team is no longer taking part. Every item not done
  then waits with the reason ``event_ended``, and there is no next step.
"""


class ReadinessItemOut(BaseModel):
    key: ItemKey
    status: ItemStatus
    reason: Reason


class TeamReadinessOut(BaseModel):
    team_id: uuid.UUID
    role: Literal["participant", "builder"]
    """Builders build with Claude Code on their own laptop; participants don't."""
    is_leader: bool
    environment: Environment
    items: list[ReadinessItemOut]
    next_step: ItemKey | None = Field(
        description="The first item the person can act on now (todo or problem); null when"
        " there is nothing for them to do"
    )
    done: int
    total: int
