"""Miro REST v2 JSON as the fake returns it.

Built from the public reference (read 2026-11-28/29): Board (``get-specific-board``,
``copy-board-1``), the policy data model (``rest-api-policy-data-model``), frame items
(``create-frame-item``, ``get-frame-item``), the boards list (``get-boards``) and items list
(``get-items``). Fields PathCreators reads are marked ``# used``. Fields whose exact shape we
couldn't confirm from the public pages are marked ``# confirm at go-live``; check them against
real answers during the ADR-007 pilot (G-21).
"""

from __future__ import annotations

from typing import Any

from tests.fakes.miro.state import Board, FakeMiroState, Item

MIRO_WEB = "https://miro.com"


def user_ref(user_id: str, name: str) -> dict[str, Any]:
    return {"id": user_id, "name": name, "type": "user"}


def view_link(board: Board) -> str:
    # confirm at go-live: trailing slash or not (both open the board).
    return f"{MIRO_WEB}/app/board/{board.id}/"


def board_json(state: FakeMiroState, board: Board, api_url: str) -> dict[str, Any]:
    me = user_ref(state.app_user_id, state.app_user_name)
    return {
        "id": board.id,  # used
        "type": "board",
        "name": board.name,  # used
        "description": board.description,  # used (our retry marker)
        "links": {
            "self": f"{api_url}/v2/boards/{board.id}",
            "related": f"{api_url}/v2/boards/{board.id}/members?limit=20&offset=0",
        },
        "createdAt": board.created_at,
        "createdBy": me,
        "modifiedAt": board.modified_at,
        "modifiedBy": me,
        "owner": me,
        "currentUserMembership": {**me, "role": "owner", "type": "board_member"},
        "policy": {
            "permissionsPolicy": dict(board.permissions),  # confirm at go-live (exact keys)
            "sharingPolicy": dict(board.sharing),  # used: sharingPolicy.access
        },
        "team": {"id": board.team_id, "name": state.team_name, "type": "team"},
        "viewLink": view_link(board),  # used
        # Not modelled: "picture", "project", "lastOpenedAt", "lastOpenedBy".
    }


def item_json(board: Board, item: Item, api_url: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": item.id,  # used
        "type": item.type,
        "data": dict(item.data),  # used: data.title (frames)
        "style": dict(item.style),
        "position": {"relativeTo": "canvas_center", **item.position},  # confirm at go-live
        "geometry": dict(item.geometry),
        "createdAt": item.created_at,
        "createdBy": {"id": item.created_by, "type": "user"},
        "modifiedAt": item.modified_at,
        "modifiedBy": {"id": item.created_by, "type": "user"},
        "links": {"self": f"{api_url}/v2/boards/{board.id}/{item.type}s/{item.id}"},
    }
    if item.parent_id:
        out["parent"] = {"id": item.parent_id, "links": {}}  # confirm at go-live
    return out


def error_json(status: int, code: str, message: str) -> dict[str, Any]:
    # confirm at go-live: Miro's error ``code`` values; the keys are documented.
    return {"status": status, "code": code, "message": message, "type": "error"}
