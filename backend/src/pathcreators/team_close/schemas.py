"""What the team page and the close report read about a team's close (E13.S2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from pathcreators.orchestrator.state.machine import EnvState
from pathcreators.orchestrator.state.models import CloseStepState

RepoState = Literal[
    "open",
    "none",
    "archiving",
    "archived",
    "transfer_requested",
    "transferred",
    "kept",
    "missing",
    "failed",
]
"""``open``: the event hasn't closed. ``none``: the team never had a repository. ``archiving``:
being made read-only. ``archived``: read-only in the org, the offer is open.
``transfer_requested``: the leader asked (notice period, then moving). ``transferred``: GitHub
accepted our request and the repository left the org. ``kept``: the offer ended; it stays in
the org, read-only. ``missing``: it left the org without PathCreators moving it (a failure).
``failed``: a step needs a person."""

AppState = Literal["open", "none", "live", "removed", "failed"]
DatabaseState = Literal["open", "none", "copying", "ready", "deleted", "failed"]


class CloseStepOut(BaseModel):
    step: str
    title: str
    state: CloseStepState
    due_at: datetime
    finished_at: datetime | None
    attempts: int
    next_attempt_at: datetime | None
    last_error: str | None
    reason: str | None
    """Why it was skipped (``no_repository``, ``not_accepted``...)."""


class RepositoryCloseOut(BaseModel):
    state: RepoState
    full_name: str | None
    url: str | None
    transferred_url: str | None
    transfer_to_login: str | None
    offer_until: datetime | None
    transfer_notice_until: datetime | None
    """A requested move waits until then; any member or the event's managers may cancel."""
    can_cancel_transfer: bool
    can_request_transfer: bool
    """The person asking may click "Move it to my GitHub account" now."""
    transfer_blocker: str | None
    """Why the leader can't ask (no verified GitHub username, the offer ended...), in plain
    words; None when they can, or for anyone who isn't the leader."""
    last_transfer_problem: str | None
    """The last transfer's outcome when it didn't work (refused, not accepted in time)."""
    error: str | None


class AppCloseOut(BaseModel):
    state: AppState
    url: str | None
    remove_at: datetime | None
    removed_at: datetime | None
    error: str | None


class DatabaseCloseOut(BaseModel):
    state: DatabaseState
    copied_at: datetime | None
    bytes: int | None
    delete_at: datetime | None
    deleted_at: datetime | None
    can_download: bool
    error: str | None


class TeamCloseOut(BaseModel):
    team_id: uuid.UUID
    environment_state: EnvState | None
    scheduled_for: datetime | None
    """Approved before the provisioning lead time: when the hosting space and database are set
    up (E13.S3's ``spend_provisioning_lead_hours`` before AI access opens)."""
    closed: bool
    """The event's close reached this team (its cut-off is recorded)."""
    policy_enabled: bool
    closes_at: datetime | None
    finished_at: datetime | None
    repository: RepositoryCloseOut
    app: AppCloseOut
    database: DatabaseCloseOut
    steps: list[CloseStepOut]


class DownloadLinkOut(BaseModel):
    url: str
    """Relative to the API (``/api/team-close/downloads/<token>``): open it while signed in."""
    expires_at: datetime
    filename: str


class CloseReportRow(BaseModel):
    team_id: uuid.UUID
    team_name: str
    environment_state: EnvState | None
    """None for a team without an environment (withdrawn before the close)."""
    repository: RepoState
    transferred_to: str | None
    transfer_notice_until: datetime | None
    """A requested move still in its notice period: it can be cancelled until then."""
    app: AppState
    database: DatabaseState
    finished: bool
    errors: list[str]
    steps: list[CloseStepOut]


class CloseReportSummary(BaseModel):
    teams: int
    finished: int
    in_progress: int
    failed: int
    repositories_transferred: int
    repositories_kept: int
    apps_removed: int
    databases_copied: int
    databases_deleted: int


class CloseReportOut(BaseModel):
    event_id: uuid.UUID
    event_name: str
    closed: bool
    closes_at: datetime | None
    policy_enabled: bool
    clean: bool
    """Every team handled so far without a failure."""
    summary: CloseReportSummary
    teams: list[CloseReportRow]
    periods: dict[str, Any]
    """The policy's periods in days (D-10), as configured."""
