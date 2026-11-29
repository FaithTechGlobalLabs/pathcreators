"""The deploy-status callback's body and what the team page reads (GIT-07, HOST-02)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.deployments.models import MESSAGE_MAX_LENGTH

ReportStatus = Literal["started", "succeeded", "failed"]


class DeployReportIn(BaseModel):
    """What ``deploy/report.sh`` sends. Everything else (repository, commit, run) comes from
    the run's verified identity token."""

    model_config = ConfigDict(extra="forbid")

    status: ReportStatus
    message: str | None = Field(default=None, max_length=MESSAGE_MAX_LENGTH)


class DeployReportOut(BaseModel):
    deployment_id: uuid.UUID
    status: Literal["in_progress", "succeeded", "failed"]


DeployState = Literal["in_progress", "succeeded", "failed", "stalled"]
"""``stalled``: started, and never said how it ended (the run was killed or lost its network)."""

PageState = Literal["no_address", "never_deployed", "deploying", "live", "failed"]
"""The headline for the team page:

* ``no_address``: the web address isn't set up yet (the hosting space is still being made);
* ``never_deployed``: the address is there, nothing has been pushed to ``main`` yet;
* ``deploying``: a deploy is running now;
* ``live``: the latest deploy succeeded;
* ``failed``: the latest deploy failed or stalled. An earlier version may still be live
  (``live`` says which).
"""


class DeploymentOut(BaseModel):
    id: uuid.UUID
    commit_sha: str
    short_sha: str
    status: DeployState
    started_at: datetime
    finished_at: datetime | None
    log_url: str
    actor: str | None
    message: str | None


class TeamDeploymentsOut(BaseModel):
    team_id: uuid.UUID
    state: PageState
    app_url: str | None
    """``https://<team>.<event>.apps.<zone>``, once the web address is set up."""
    live: DeploymentOut | None
    """The latest deploy that succeeded: what the address serves now."""
    latest: DeploymentOut | None
    recent: list[DeploymentOut]
    """Newest first, at most ``deployments_recent_limit``."""
