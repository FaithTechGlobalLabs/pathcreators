"""What the team page reads about the team's repository (TBX-01, GIT-01 … GIT-05)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.team_repos.models import REPO_NAME_MAX_LENGTH

Stage = Literal[
    "not_approved", "waiting_for_environment", "can_create", "creating", "ready", "failed"
]
"""Where the repository stands, for the page:

* ``not_approved``: the team isn't approved (or is being removed);
* ``waiting_for_environment``: approved, the hosting space and database aren't ready yet;
* ``can_create``: ready for **Create repository** (the environment is ``AwaitingRepo``);
* ``creating``: asked for; GitHub is working on it;
* ``ready``: created, deploys wired, members invited (the environment is ``Ready`` or later);
* ``failed``: creating it gave up; the leader can try again.
"""

InviteStatus = Literal[
    "no_username",
    "username_unconfirmed",
    "not_invited",
    "pending",
    "accepted",
    "expired",
    "failed",
    "removed_on_github",
    "removing",
    "account_gone",
]
"""Each member's GitHub invitation (GIT-05: *not invited / pending / accepted*), in detail:
``no_username`` and ``username_unconfirmed`` are "not invited" because the intake has no
verified GitHub account for them yet (they are invited as soon as it has); ``account_gone``:
their verified account no longer exists on GitHub, so they need to give their current one."""


class RepositoryOut(BaseModel):
    name: str
    full_name: str | None
    url: str | None


class MissingUsernameOut(BaseModel):
    """A builder the repository can't invite yet (GIT-02)."""

    user_id: uuid.UUID
    display_name: str
    reason: Literal["missing", "unconfirmed"]
    """No GitHub username in their intake, or one GitHub hasn't confirmed for them yet."""


class MemberInviteOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    is_leader: bool
    is_builder: bool
    github_login: str | None
    status: InviteStatus
    invited_at: datetime | None
    accepted_at: datetime | None
    accepted_login: str | None
    """The GitHub account that accepted, as GitHub reported it."""
    error: str | None
    can_resend: bool
    """The person asking may resend this invitation now."""


class TeamRepositoryOut(BaseModel):
    team_id: uuid.UUID
    stage: Stage
    environment_state: str | None
    can_create: bool
    """The person asking may click **Create repository** (the leader, at ``can_create`` or
    ``failed``)."""
    suggested_name: str | None
    repository: RepositoryOut | None
    error: str | None
    """Why creating it failed, in plain words (``failed``)."""
    missing_usernames: list[MissingUsernameOut]
    members: list[MemberInviteOut]
    resends_per_day: int
    orphaned_repository: str | None = None
    """Managers only: a repository an earlier attempt made under another name, to tidy up."""


class CreateRepositoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=REPO_NAME_MAX_LENGTH + 20)
