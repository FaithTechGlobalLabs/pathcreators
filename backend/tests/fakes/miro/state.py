"""The fake Miro's in-memory model: one Miro team, its boards and their items, the app's token,
credit-based rate limits and injected faults."""

from __future__ import annotations

import copy
import secrets
import string
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

ACCESS = ("private", "view", "comment", "edit")
"""``sharingPolicy.access`` / ``teamAccess`` / ``organizationAccess`` (policy data model)."""

INVITE_ACCESS = ("viewer", "commenter", "editor", "coowner", "owner", "guest", "no_access")
"""``sharingPolicy.inviteToAccountAndBoardLinkAccess``."""

CREDITS = {1: 50, 2: 100, 3: 500, 4: 2000}
"""Credits per call by rate-limit level (ADR-007 evidence)."""

CREDITS_PER_MINUTE = 100_000
"""Confirm at go-live: the REST figure from ``X-RateLimit-Limit`` (ADR-007 says 100,000/min on
the SDK page, 10,000/min in older docs)."""


def iso(ts: float | None = None) -> str:
    moment = datetime.fromtimestamp(ts if ts is not None else time.time(), UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class Item:
    id: str
    type: str  # "frame", "sticky_note"
    data: dict[str, Any]
    style: dict[str, Any]
    position: dict[str, Any]
    geometry: dict[str, Any]
    created_at: str
    modified_at: str
    created_by: str
    parent_id: str | None = None


@dataclass
class Board:
    id: str
    name: str
    description: str
    team_id: str
    sharing: dict[str, str]
    permissions: dict[str, str]
    created_at: str
    modified_at: str
    owner_id: str
    copied_from: str | None = None
    items: dict[str, Item] = field(default_factory=dict)


@dataclass
class Fault:
    kind: Literal["rate_limit", "server_error"]
    method: str | None
    path_prefix: str
    remaining: int
    retry_after: float = 1.0
    send_retry_after: bool = False
    """Real Miro is documented to send ``X-RateLimit-Reset``; whether it also sends
    ``Retry-After`` is to confirm at go-live. Off by default so the client's reset path runs."""


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    body: Any


class FakeMiroState:
    def __init__(self, *, token: str | None = None, team_id: str = "3458764500000000001") -> None:
        self.lock = threading.RLock()
        self.token = token or secrets.token_urlsafe(32)
        self.team_id = team_id
        self.team_name = "FaithTech"
        self.app_user_id = "3458764500000000101"
        self.app_user_name = "PathCreators app"
        self.boards: dict[str, Board] = {}
        self.faults: list[Fault] = []
        self.requests: list[Request] = []
        self.credits_used = 0
        self.window_started = time.time()
        self._next_item = 3458764517517800000

    # --- ids ---------------------------------------------------------------------------------

    def new_board_id(self) -> str:
        """Miro board ids look like ``uXjVOD7DAx0=``."""
        alphabet = string.ascii_letters + string.digits + "_-"
        while True:
            board_id = "uXjV" + "".join(secrets.choice(alphabet) for _ in range(7)) + "="
            if board_id not in self.boards:
                return board_id

    def new_item_id(self) -> str:
        self._next_item += 1 + secrets.randbelow(1000)
        return str(self._next_item)

    # --- boards ------------------------------------------------------------------------------

    def default_sharing(self) -> dict[str, str]:
        return {
            "access": "private",
            "inviteToAccountAndBoardLinkAccess": "no_access",
            "organizationAccess": "private",
            "teamAccess": "edit",
        }

    def add_board(self, name: str, description: str = "", **sharing: str) -> Board:
        with self.lock:
            now = iso()
            board = Board(
                id=self.new_board_id(),
                name=name,
                description=description,
                team_id=self.team_id,
                sharing={**self.default_sharing(), **sharing},
                permissions={
                    "collaborationToolsStartAccess": "all_editors",
                    "copyAccess": "team_editors",
                    "sharingAccess": "team_members_with_editing_rights",
                },
                created_at=now,
                modified_at=now,
                owner_id=self.app_user_id,
            )
            self.boards[board.id] = board
            return board

    def add_template(self) -> Board:
        """Our own template board (go-live: made by the FaithTech Miro admin, G-21), with the
        frames and a sticky note every team board starts from."""
        board = self.add_board("PathCreators team board template", "Copied for every team")
        for i, title in enumerate(("Problem", "Ideas", "Plan")):
            self.add_item(
                board.id,
                "frame",
                {"title": title, "format": "custom", "type": "freeform", "showContent": True},
                position={"x": i * 1200.0, "y": 0.0},
                geometry={"width": 1000.0, "height": 800.0},
            )
        self.add_item(board.id, "sticky_note", {"content": "Start here", "shape": "square"})
        return board

    def board(self, board_id: str) -> Board:
        board = self.boards.get(board_id)
        if board is None:
            raise FakeError(404, "2.0703", "Board not found")
        return board

    def copy_board(
        self,
        source_id: str,
        *,
        name: str | None,
        description: str | None,
        sharing: dict[str, str] | None,
        team_id: str | None,
    ) -> Board:
        with self.lock:
            source = self.board(source_id)
            if team_id is not None and team_id != self.team_id:
                raise FakeError(403, "3.0302", "The app can't create boards in that team")
            copy_board = self.add_board(
                name if name is not None else f"Copy of {source.name}",
                description if description is not None else source.description,
            )
            copy_board.copied_from = source.id
            copy_board.permissions = dict(source.permissions)
            if sharing:
                copy_board.sharing.update(sharing)
            for item in source.items.values():
                clone = copy.deepcopy(item)
                clone.id = self.new_item_id()
                clone.created_at = clone.modified_at = copy_board.created_at
                copy_board.items[clone.id] = clone
            return copy_board

    def add_item(
        self,
        board_id: str,
        kind: str,
        data: dict[str, Any],
        *,
        style: dict[str, Any] | None = None,
        position: dict[str, Any] | None = None,
        geometry: dict[str, Any] | None = None,
        created_by: str | None = None,
        parent_id: str | None = None,
    ) -> Item:
        with self.lock:
            board = self.board(board_id)
            now = iso()
            item = Item(
                id=self.new_item_id(),
                type=kind,
                data=dict(data),
                style=dict(style or {}),
                position={"x": 0.0, "y": 0.0, "origin": "center", **(position or {})},
                geometry=dict(geometry or {"width": 199.0, "height": 228.0}),
                created_at=now,
                modified_at=now,
                created_by=created_by or self.app_user_id,
                parent_id=parent_id,
            )
            board.items[item.id] = item
            board.modified_at = now
            return item

    def visitor_adds_sticky_note(
        self, board_id: str, content: str, *, frame_id: str | None = None
    ) -> Item:
        """Someone with the board link and **no Miro account** adds a sticky note (A-6). Miro
        lets them only when ``sharingPolicy.access`` is ``edit`` (on Starter or above). A test
        control, not a Miro API."""
        board = self.board(board_id)
        if board.sharing.get("access") != "edit":
            raise FakeError(403, "visitor.forbidden", "Anyone with the link can't edit this board")
        return self.add_item(
            board_id,
            "sticky_note",
            {"content": content, "shape": "square"},
            created_by="visitor",
            parent_id=frame_id,
        )

    def delete_item(self, board_id: str, item_id: str, kind: str | None = None) -> None:
        with self.lock:
            board = self.board(board_id)
            item = board.items.get(item_id)
            if item is None or (kind is not None and item.type != kind):
                raise FakeError(404, "2.0704", "Item not found")
            del board.items[item_id]
            # confirm at go-live: whether deleting a frame deletes its children. The fake keeps
            # them (unparented), the cautious reading; PathCreators deletes them itself first.
            for child in board.items.values():
                if child.parent_id == item_id:
                    child.parent_id = None

    # --- limits and faults -------------------------------------------------------------------

    def spend(self, level: int) -> tuple[int, int, int]:
        """Charge a call; returns (limit, remaining, reset epoch)."""
        with self.lock:
            now = time.time()
            if now - self.window_started >= 60:
                self.window_started, self.credits_used = now, 0
            self.credits_used += CREDITS[level]
            reset = int(self.window_started + 60)
            remaining = max(CREDITS_PER_MINUTE - self.credits_used, 0)
            return CREDITS_PER_MINUTE, remaining, reset

    def take_fault(self, method: str, path: str) -> Fault | None:
        with self.lock:
            for fault in self.faults:
                if (
                    fault.remaining > 0
                    and path.startswith(fault.path_prefix)
                    and (fault.method is None or fault.method == method)
                ):
                    fault.remaining -= 1
                    return fault
            return None

    def calls(self, method: str, path_prefix: str = "") -> list[Request]:
        return [r for r in self.requests if r.method == method and r.path.startswith(path_prefix)]
