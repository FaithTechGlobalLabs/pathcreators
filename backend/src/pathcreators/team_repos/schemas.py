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
    deploy_secret_warning: str | None = None
    """Managers only: the deploy credential is repository-wide because the GitHub org's plan
    has no private-repo environments (F-03); what that means and how to change it."""


class CreateRepositoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=REPO_NAME_MAX_LENGTH + 20)


class CreatorRepositoryLinksOut(BaseModel):
    """The repository as Creator needs it on the builder's computer (INS-06)."""

    name: str
    full_name: str
    url: str
    """The repository's page on GitHub."""
    clone_url: str
    """What ``git clone`` takes (HTTPS; Creator may use the SSH form when that is how the
    builder signs in to GitHub)."""
    invitation_url: str
    """Where the builder accepts their invitation on GitHub."""


class CreatorInviteOut(BaseModel):
    status: InviteStatus
    github_login: str | None
    """The GitHub account the invitation is for (the one the builder must be signed in as)."""
    accepted_login: str | None
    can_resend: bool
    """The builder may ask for a fresh invitation now (``POST .../resend``)."""
    resends_per_day: int


class CreatorRepositoryOut(BaseModel):
    """``GET /api/creator/repository``: the builder's team repository and their own
    invitation, for ``creator setup`` and ``creator doctor`` (INS-06, INS-10)."""

    team_id: uuid.UUID
    stage: Stage
    repository: CreatorRepositoryLinksOut | None
    """Set once GitHub has created it (``stage`` is ``ready`` or later)."""
    invite: CreatorInviteOut
