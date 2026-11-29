"""Team close settings (E13.S2; env ``PATHCREATORS_TEAM_CLOSE_*``).

The close policy's *periods* (how long the transfer offer, the app and the database last) are
in the shared ``pathcreators.close_policy`` (``ClosePolicySettings``), which E13.S1's reminders
also read. These are the mechanics around them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from pathcreators.settings import ModuleSettings


class TeamCloseSettings(ModuleSettings):
    team_close_dump_store: Literal["local"] = "local"
    """Where encrypted database copies are kept. ``local``: private files under
    ``team_close_dump_dir``. Object storage is the go-live alternative
    (``storage.DumpStore`` is the interface to implement)."""
    team_close_dump_dir: str | None = None
    """The local store's folder: an **absolute** path the API and the worker both see (a
    shared volume). Required in staging and production; locally and in tests it defaults to
    ``.run/team-close-dumps``. Folders are created 0700, files 0600."""
    team_close_dump_max_mb: int = Field(default=2048, ge=1, le=100_000)
    """A copy larger than this is refused (the step fails visibly and the database is kept
    until a person raises the limit or cleans the data up)."""
    team_close_pg_dump_path: str = "pg_dump"
    """``pg_dump`` of the teams server's major version (or newer)."""
    team_close_pg_restore_path: str = "pg_restore"
    """``pg_restore``, to check a copy reads back (``--list``) before the database goes."""
    team_close_dump_timeout_seconds: int = Field(default=240, ge=10, le=3600)
    """A copy taking longer is stopped and retried (keep it under
    ``orchestrator_step_timeout_seconds``)."""
    team_close_download_link_minutes: int = Field(default=10, ge=1, le=1440)
    """How long a download link works once a member asked for it (and only once)."""
    team_close_transfer_notice_hours: int = Field(default=24, ge=1, le=24 * 7)
    """After the leader asks to move the repository, every member is emailed and may cancel
    for this long; only then does the transfer run."""
    team_close_transfer_accept_hours: int = Field(default=24, ge=1, le=24)
    """A transfer GitHub hasn't finished after this long is given up: the repository is
    archived again (GitHub's transfer requests expire after a day)."""
    team_close_transfer_check_seconds: int = Field(default=60, ge=5, le=3600)
    """How often a transfer under way is checked."""
