"""Where each team's Miro space is, and how it got there (E08.S1, BRN-01, BRN-02, ADR-007).

* ``team_boards``: one row per team that has (or should have) a board. ``mode`` is the event's
  ``miro_mode`` when the row was first written: ``board`` (its own board, the default) or
  ``frame`` (a frame on the event's shared board). The ids and links are only ever shown to the
  team's members and its event managers (``pathcreators/api/team_boards.py``).
* ``event_miro_boards``: frame mode only, the event's one shared board.

A team that is approved but has no row yet is *being prepared* (its ``team.approved`` event is
waiting or retrying in the outbox). ``state``:

* ``ready``: the board (or frame) exists and anyone with the link can edit it (A-6).
* ``not_configured``: Miro isn't set up on this server yet (no token or template board). Run
  ``python -m pathcreators.domain.boards sync`` once it is.
* ``failed``: Miro refused in a way retrying won't fix, or every outbox attempt failed.
  ``last_error`` says why (never a token). ``sync`` tries again.
* ``archived``: the team was withdrawn or rejected, and Miro **confirmed** link access to its
  own board is off (the board itself is kept, owned by FaithTech's Miro team), or in frame mode
  its frame was deleted. A re-approval turns the board back on (frame mode: a new frame).
* ``archive_failed``: the team was withdrawn or rejected but turning off link access (or
  deleting its frame) didn't succeed; ``last_error`` says why and ``sync`` tries again. The
  link may still work until then.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams and events tables)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

LINK_MAX_LENGTH = 500
MIRO_ID_MAX_LENGTH = 64
ERROR_MAX_LENGTH = 500


class BoardState(StrEnum):
    READY = "ready"
    NOT_CONFIGURED = "not_configured"
    FAILED = "failed"
    ARCHIVED = "archived"
    ARCHIVE_FAILED = "archive_failed"


class BoardMode(StrEnum):
    BOARD = "board"
    FRAME = "frame"


class TeamBoard(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_boards"
    __table_args__ = (
        CheckConstraint(
            "state IN ('ready', 'not_configured', 'failed', 'archived', 'archive_failed')",
            name="known_state",
        ),
        CheckConstraint("mode IN ('board', 'frame')", name="known_mode"),
        CheckConstraint(
            "state <> 'ready' OR (miro_board_id IS NOT NULL AND view_link IS NOT NULL"
            " AND embed_url IS NOT NULL)",
            name="ready_has_links",
        ),
        CheckConstraint("mode = 'frame' OR miro_frame_id IS NULL", name="frame_only_in_frame_mode"),
        CheckConstraint(
            "view_link IS NULL OR view_link LIKE 'https://miro.com/%'", name="view_link_is_miro"
        ),
        CheckConstraint(
            "embed_url IS NULL OR embed_url LIKE 'https://miro.com/%'", name="embed_url_is_miro"
        ),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), unique=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(8))
    state: Mapped[str] = mapped_column(String(16))
    miro_board_id: Mapped[str | None] = mapped_column(String(MIRO_ID_MAX_LENGTH))
    miro_frame_id: Mapped[str | None] = mapped_column(String(MIRO_ID_MAX_LENGTH))
    view_link: Mapped[str | None] = mapped_column(String(LINK_MAX_LENGTH))
    """``https://miro.com/app/board/...``: the "Open in Miro" link."""
    embed_url: Mapped[str | None] = mapped_column(String(LINK_MAX_LENGTH))
    """``https://miro.com/app/live-embed/...``: the team page's iframe."""
    last_error: Mapped[str | None] = mapped_column(Text)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EventMiroBoard(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "event_miro_boards"

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), unique=True
    )
    miro_board_id: Mapped[str] = mapped_column(String(MIRO_ID_MAX_LENGTH))
    frames: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Frames placed so far: the next team's frame goes in this slot of the grid."""
