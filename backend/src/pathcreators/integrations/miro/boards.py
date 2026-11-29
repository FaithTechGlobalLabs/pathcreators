"""Team boards on the Miro side: copy the template, share it, embed it, frame a shared board,
lock, retire and replace boards.

No database here: ``pathcreators.domain.boards`` keeps the state and calls these. Every
function converges, so the outbox can run it again after any failure:

* it reuses an id it is given (checking the object still exists in Miro),
* otherwise it **always looks first** for the object an earlier attempt may have made before
  failing (its transaction rolled back, so our database doesn't know): boards by name, newest
  first, every page, with an exact ``description`` marker that names the team (or the board a
  replacement replaces); frames by a marker that names the team in their title,
* and only then creates one.

Why a deterministic marker rather than a request id saved before calling Miro: an outbox
subscriber may not commit (its writes commit with the delivery record or roll back with it), so
a row saved "before the call" disappears exactly when it would be needed. A marker derived from
the team id survives any rollback. Miro's search may lag behind a board copied seconds earlier
(to confirm at go-live); the copy is the last step of a subscriber, so that window is small.

**Links.** ``view_link`` is the board's ``viewLink`` from Miro; ``embed_url`` is Miro's Live
Embed URL. Both are always ``https://miro.com/...``: anything else Miro might return is
replaced by the URL we build from the id, since the web app puts them in a link and an iframe.
Frame links add ``moveToWidget=<frame id>`` so the board opens on the team's frame. The Live
Embed parameters (``embedAutoplay=true``, editing for anyone with the link inside the iframe)
are **to confirm at go-live** in the ADR-007 pilot check.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from urllib.parse import quote

from pathcreators.integrations.miro.client import MiroBoard, MiroClient, MiroFrame, board_name
from pathcreators.integrations.miro.errors import (
    MiroNotConfiguredError,
    MiroNotFoundError,
    MiroRequestError,
)
from pathcreators.integrations.miro.settings import MiroSettings

MIRO_ORIGIN = "https://miro.com"
FRAME_WIDTH = 2400
FRAME_HEIGHT = 1600
FRAME_GAP = 400
FRAMES_PER_ROW = 4


@dataclass(frozen=True)
class TeamRef:
    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    event_name: str


@dataclass(frozen=True)
class BoardLinks:
    """What ``create_team_board`` returns (ADR-007): where the team's space is."""

    board_id: str
    view_link: str
    embed_url: str
    frame_id: str | None = None


def team_marker(team_id: uuid.UUID) -> str:
    """Written as the board description, so a retry can find a board it already made."""
    return f"PathCreators team board. Ref: team:{team_id}"


def replacement_marker(team_id: uuid.UUID, old_board_id: str) -> str:
    """A new board for a team replacing ``old_board_id`` (``rotate``): unique per old board."""
    return f"PathCreators team board. Ref: team:{team_id} replaces:{old_board_id}"


def retired_marker(team_id: uuid.UUID) -> str:
    """A replaced board: link access off, and no longer findable as the team's board."""
    return f"PathCreators team board, replaced (link turned off). Ref: retired-team:{team_id}"


def event_marker(event_id: uuid.UUID) -> str:
    return f"PathCreators shared board for an event (one frame per team). Ref: event:{event_id}"


def frame_marker(team_id: uuid.UUID) -> str:
    """Frames have no description, so their title ends with this: ``[ref <team id>]``."""
    return f"[ref {team_id}]"


def frame_title(team: TeamRef) -> str:
    return f"{' '.join(team.team_name.split())} {frame_marker(team.team_id)}"


def _segment(board_id: str) -> str:
    return quote(board_id, safe="=")


def view_link(board: MiroBoard, frame_id: str | None = None) -> str:
    link = board.view_link
    if not link.startswith(f"{MIRO_ORIGIN}/") or any(c in link for c in "\"'<> "):
        link = f"{MIRO_ORIGIN}/app/board/{_segment(board.id)}/"
    if frame_id:
        link += ("&" if "?" in link else "?") + f"moveToWidget={quote(frame_id)}"
    return link


def embed_url(board_id: str, frame_id: str | None = None) -> str:
    # confirm at go-live: Live Embed's autoplay parameter name (embedAutoplay).
    url = f"{MIRO_ORIGIN}/app/live-embed/{_segment(board_id)}/?embedAutoplay=true"
    if frame_id:
        url += f"&moveToWidget={quote(frame_id)}"
    return url


def frame_position(slot: int) -> tuple[float, float]:
    """Frames are laid out left to right, ``FRAMES_PER_ROW`` per row, from the canvas centre."""
    row, col = divmod(max(slot, 0), FRAMES_PER_ROW)
    return (
        float(col * (FRAME_WIDTH + FRAME_GAP)),
        float(row * (FRAME_HEIGHT + FRAME_GAP)),
    )


class TeamBoards:
    def __init__(self, client: MiroClient, settings: MiroSettings) -> None:
        missing = settings.missing()
        if missing:
            raise MiroNotConfiguredError("Miro isn't set up on this server: " + ", ".join(missing))
        self.client = client
        self.settings = settings
        self.template_id = (settings.miro_template_board_id or "").strip()

    async def _existing(self, board_id: str | None) -> MiroBoard | None:
        if not board_id:
            return None
        try:
            return await self.client.get_board(board_id)
        except MiroNotFoundError:
            return None  # deleted in Miro: make a new one

    async def _find(self, name: str, marker: str) -> MiroBoard | None:
        found = await self.client.find_boards(name, team_id=self.settings.miro_team_id)
        return next((b for b in found if b.description == marker), None)

    async def _board(
        self, name: str, marker: str, board_id: str | None, *, copy_from: str | None = None
    ) -> MiroBoard:
        board = await self._existing(board_id)
        if board is None:
            board = await self._find(name, marker)
        if board is None:
            board = await self.client.copy_board(
                copy_from or self.template_id,
                name=name,
                description=marker,
                team_id=self.settings.miro_team_id,
                access="edit",
            )
        if board.sharing_access != "edit":
            board = await self.client.set_sharing(board.id, "edit")
        return board

    async def team_board(self, team: TeamRef, *, board_id: str | None = None) -> BoardLinks:
        """Board-per-team mode: the team's own copy of the template, editable by link."""
        name = board_name(self.settings.miro_board_name_prefix, team.team_name)
        board = await self._board(name, team_marker(team.team_id), board_id)
        return BoardLinks(board.id, view_link(board), embed_url(board.id))

    async def shared_board(self, team: TeamRef, *, board_id: str | None = None) -> MiroBoard:
        """Frame mode: the event's one shared board (copied from the template once)."""
        name = board_name(self.settings.miro_board_name_prefix, team.event_name)
        return await self._board(name, event_marker(team.event_id), board_id)

    async def team_frame(
        self, shared: MiroBoard, team: TeamRef, *, slot: int, frame_id: str | None = None
    ) -> BoardLinks:
        """Frame mode: the team's frame on the shared board. **Every team can see and edit
        every other team's frame** here (BRN-02 doesn't hold; ADR-007 option C)."""
        frame: MiroFrame | None = None
        if frame_id:
            try:
                frame = await self.client.get_frame(shared.id, frame_id)
            except MiroNotFoundError:
                frame = None
        if frame is None:
            marker = frame_marker(team.team_id)
            frame = next(
                (f for f in await self.client.find_frames(shared.id) if f.title.endswith(marker)),
                None,
            )
        if frame is None:
            x, y = frame_position(slot)
            frame = await self.client.create_frame(
                shared.id, title=frame_title(team), x=x, y=y, width=FRAME_WIDTH, height=FRAME_HEIGHT
            )
        return BoardLinks(
            shared.id, view_link(shared, frame.id), embed_url(shared.id, frame.id), frame.id
        )

    async def lock(self, board_id: str, *, description: str | None = None) -> None:
        """Turn off link access, and confirm Miro did. A board already gone counts as done.
        Raises ``MiroError`` when access isn't confirmed off."""
        try:
            board = await self.client.update_board(
                board_id, access="private", description=description
            )
        except MiroNotFoundError:
            return
        if board.sharing_access != "private":
            raise MiroRequestError("Miro didn't confirm that link access is off")

    async def remove_frame(self, shared_board_id: str, frame_id: str) -> None:
        """Frame mode, withdrawn or rejected team: delete what is inside its frame, then the
        frame (whether Miro deletes a frame's contents with it is to confirm at go-live, so we
        don't rely on it). Already gone counts as done."""
        try:
            children = await self.client.find_children(shared_board_id, frame_id)
        except MiroNotFoundError:
            return
        for item_id in children:
            try:
                await self.client.delete_item(shared_board_id, item_id)
            except MiroNotFoundError:
                continue
        try:
            await self.client.delete_frame(shared_board_id, frame_id)
        except MiroNotFoundError:
            return

    async def replace(self, team: TeamRef, old_board_id: str) -> BoardLinks:
        """A new link for a team: copy its board (work included) to a new board shared by link,
        then lock the old one and retire its marker, so the old link stops working and a later
        retry can't find and reopen it. Safe to run again for the same old board."""
        name = board_name(self.settings.miro_board_name_prefix, team.team_name)
        board = await self._board(
            name, replacement_marker(team.team_id, old_board_id), None, copy_from=old_board_id
        )
        await self.lock(old_board_id, description=retired_marker(team.team_id))
        return BoardLinks(board.id, view_link(board), embed_url(board.id))
