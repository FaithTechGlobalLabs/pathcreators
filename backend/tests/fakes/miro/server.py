"""The fake Miro as a FastAPI app: REST v2 under ``/v2``, test controls under ``/_fake``.

Every ``/v2`` call needs ``Authorization: Bearer <the app's token>`` (401 otherwise), is charged
credits by its rate-limit level and answers with ``X-RateLimit-Limit``, ``-Remaining`` and
``-Reset`` headers. Injected faults (``state.faults``) answer 429 or 5xx instead.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import RequestResponseEndpoint

from tests.fakes.miro.shapes import board_json, error_json, item_json
from tests.fakes.miro.state import ACCESS, INVITE_ACCESS, FakeError, FakeMiroState
from tests.fakes.miro.state import Request as Logged

FRAME_FORMATS = (
    "custom",
    "desktop",
    "phone",
    "tablet",
    "a4",
    "letter",
    "ratio_1x1",
    "ratio_4x3",
    "ratio_16x9",
)
FRAME_TYPES = ("freeform", "heap", "grid", "rows", "columns")  # confirm at go-live

LEVELS: list[tuple[str, re.Pattern[str], int]] = [
    ("PUT", re.compile(r"^/v2/boards$"), 4),
    ("GET", re.compile(r"^/v2/boards$"), 1),
    ("GET", re.compile(r"^/v2/boards/[^/]+$"), 1),
    ("PATCH", re.compile(r"^/v2/boards/[^/]+$"), 2),
    ("POST", re.compile(r"^/v2/boards/[^/]+/frames$"), 2),
    ("GET", re.compile(r"^/v2/boards/[^/]+/frames/[^/]+$"), 1),
    ("GET", re.compile(r"^/v2/boards/[^/]+/items$"), 1),
    ("DELETE", re.compile(r"^/v2/boards/[^/]+/(frames|items)/[^/]+$"), 3),
]


def _level(method: str, path: str) -> int:
    for m, pattern, level in LEVELS:
        if m == method and pattern.match(path):
            return level
    return 1


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> Response:
    return JSONResponse(error_json(status, code, message), status_code=status, headers=headers)


async def _json(request: Request, *, required: bool = False) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        if required:
            raise FakeError(400, "2.0001", "Request body is required")
        return {}
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise FakeError(400, "2.0002", "Invalid JSON") from exc
    if not isinstance(body, dict):
        raise FakeError(400, "2.0002", "Body must be an object")
    return body


def _check_policy(policy: Any) -> dict[str, str]:
    """Validate ``policy.sharingPolicy`` and return the fields to set."""
    if policy is None:
        return {}
    if not isinstance(policy, dict):
        raise FakeError(400, "2.0003", "policy must be an object")
    sharing = policy.get("sharingPolicy") or {}
    if not isinstance(sharing, dict):
        raise FakeError(400, "2.0003", "sharingPolicy must be an object")
    out: dict[str, str] = {}
    for key in ("access", "teamAccess", "organizationAccess"):
        if key in sharing:
            if sharing[key] not in ACCESS:
                raise FakeError(400, "2.0003", f"Invalid value for sharingPolicy.{key}")
            out[key] = sharing[key]
    key = "inviteToAccountAndBoardLinkAccess"
    if key in sharing:
        if sharing[key] not in INVITE_ACCESS:
            raise FakeError(400, "2.0003", f"Invalid value for sharingPolicy.{key}")
        out[key] = sharing[key]
    return out


def _check_name(body: dict[str, Any]) -> tuple[str | None, str | None]:
    name = body.get("name")
    if name is not None and (not isinstance(name, str) or not 1 <= len(name) <= 60):
        raise FakeError(400, "2.0004", "name must be 1-60 characters")
    description = body.get("description")
    if description is not None and (not isinstance(description, str) or len(description) > 300):
        raise FakeError(400, "2.0004", "description must be at most 300 characters")
    return name, description


def create_app(state: FakeMiroState, api_url: str) -> FastAPI:
    app = FastAPI(title="fake Miro", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fake = state

    @app.exception_handler(FakeError)
    async def fake_error(_request: Request, exc: FakeError) -> Response:
        return _error(exc.status, exc.code, exc.message)

    @app.middleware("http")
    async def gate(request: Request, call_next: RequestResponseEndpoint) -> Response:
        path, method = request.url.path, request.method
        if not path.startswith("/v2/"):
            return await call_next(request)
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return _error(401, "tokenNotProvided", "No access token provided")
        if token.strip() != state.token:
            return _error(401, "tokenNotFound", "Access token is invalid or revoked")
        limit, remaining, reset = state.spend(_level(method, path))
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset),
        }
        fault = state.take_fault(method, path)
        if fault is not None and fault.kind == "rate_limit":
            headers["X-RateLimit-Remaining"] = "0"
            headers["X-RateLimit-Reset"] = str(int(time.time() + fault.retry_after))
            if fault.send_retry_after:
                headers["Retry-After"] = str(int(fault.retry_after))
            return _error(429, "tooManyRequests", "Rate limit exceeded", headers)
        if fault is not None:
            return _error(503, "serviceUnavailable", "Service temporarily unavailable", headers)
        response = await call_next(request)
        response.headers.update(headers)
        return response

    def log(request: Request, body: Any = None) -> None:
        state.requests.append(
            Logged(request.method, request.url.path, dict(request.query_params), body)
        )

    # --- boards ------------------------------------------------------------------------------

    @app.put("/v2/boards")
    async def copy_board(request: Request) -> Response:
        body = await _json(request)
        log(request, body)
        source = request.query_params.get("copy_from")
        if not source:
            raise FakeError(400, "2.0005", "copy_from is required")
        name, description = _check_name(body)
        sharing = _check_policy(body.get("policy"))
        team_id = body.get("teamId")
        board = state.copy_board(
            source,
            name=name,
            description=description,
            sharing=sharing,
            team_id=str(team_id) if team_id is not None else None,
        )
        return JSONResponse(board_json(state, board, api_url), status_code=201)

    @app.get("/v2/boards")
    async def list_boards(request: Request) -> Response:
        log(request)
        q = request.query_params
        try:
            limit = min(max(int(q.get("limit", "20")), 1), 50)
            offset = max(int(q.get("offset", "0")), 0)
        except ValueError as exc:
            raise FakeError(400, "2.0006", "limit and offset must be numbers") from exc
        # Real Miro also searches board content; the fake searches names (what we rely on).
        query = (q.get("query") or "").lower()
        team = q.get("team_id")
        sort = q.get("sort", "default")
        if sort not in (
            "default",
            "last_modified",
            "last_opened",
            "last_created",
            "alphabetically",
        ):
            raise FakeError(400, "2.0006", "Invalid sort")
        with state.lock:
            boards = [
                b
                for b in state.boards.values()
                if (not query or query in b.name.lower()) and (not team or b.team_id == team)
            ]
        if sort == "last_created":
            boards.reverse()  # insertion order is creation order
        elif sort == "alphabetically":
            boards.sort(key=lambda b: b.name.lower())
        page = boards[offset : offset + limit]
        links: dict[str, str] = {"self": str(request.url)}
        if offset + limit < len(boards):
            links["next"] = f"{api_url}/v2/boards?limit={limit}&offset={offset + limit}"
        return JSONResponse(
            {
                "data": [board_json(state, b, api_url) for b in page],
                "total": len(boards),
                "size": len(page),
                "offset": offset,
                "limit": limit,
                "links": links,
                "type": "list",
            }
        )

    @app.get("/v2/boards/{board_id}")
    async def get_board(board_id: str, request: Request) -> Response:
        log(request)
        return JSONResponse(board_json(state, state.board(board_id), api_url))

    @app.patch("/v2/boards/{board_id}")
    async def update_board(board_id: str, request: Request) -> Response:
        body = await _json(request, required=True)
        log(request, body)
        board = state.board(board_id)
        name, description = _check_name(body)
        sharing = _check_policy(body.get("policy"))
        with state.lock:
            if name is not None:
                board.name = name
            if description is not None:
                board.description = description
            board.sharing.update(sharing)
        return JSONResponse(board_json(state, board, api_url))

    # --- frames and items --------------------------------------------------------------------

    @app.post("/v2/boards/{board_id}/frames")
    async def create_frame(board_id: str, request: Request) -> Response:
        body = await _json(request, required=True)
        log(request, body)
        state.board(board_id)
        data = body.get("data") or {}
        if not isinstance(data, dict):
            raise FakeError(400, "2.0007", "data must be an object")
        if data.get("format", "custom") not in FRAME_FORMATS:
            raise FakeError(400, "2.0007", "Invalid frame format")
        if data.get("type", "freeform") not in FRAME_TYPES:
            raise FakeError(400, "2.0007", "Invalid frame type")
        geometry = body.get("geometry") or {}
        for key in ("width", "height"):
            value = geometry.get(key)
            if value is not None and (not isinstance(value, int | float) or value <= 0):
                raise FakeError(400, "2.0007", f"geometry.{key} must be positive")
        position = body.get("position") or {}
        item = state.add_item(
            board_id,
            "frame",
            {
                "title": str(data.get("title", "")),
                "format": data.get("format", "custom"),
                "type": data.get("type", "freeform"),
                "showContent": bool(data.get("showContent", True)),
            },
            style={"fillColor": (body.get("style") or {}).get("fillColor", "#ffffffff")},
            position={k: position[k] for k in ("x", "y", "origin") if k in position},
            geometry={"width": 100.0, "height": 100.0, **geometry},
        )
        return JSONResponse(item_json(state.board(board_id), item, api_url), status_code=201)

    @app.get("/v2/boards/{board_id}/frames/{item_id}")
    async def get_frame(board_id: str, item_id: str, request: Request) -> Response:
        log(request)
        board = state.board(board_id)
        item = board.items.get(item_id)
        if item is None or item.type != "frame":
            raise FakeError(404, "2.0704", "Item not found")
        return JSONResponse(item_json(board, item, api_url))

    @app.get("/v2/boards/{board_id}/items")
    async def list_items(board_id: str, request: Request) -> Response:
        log(request)
        board = state.board(board_id)
        q = request.query_params
        kind = q.get("type")
        try:
            limit = min(max(int(q.get("limit", "10")), 10), 50)
            start = int(q.get("cursor") or 0)
        except ValueError as exc:
            raise FakeError(400, "2.0006", "limit and cursor must be numbers") from exc
        parent = q.get("parent_item_id")
        items = [
            i
            for i in board.items.values()
            if (not kind or i.type == kind) and (not parent or i.parent_id == parent)
        ]
        page = items[start : start + limit]
        out: dict[str, Any] = {
            "data": [item_json(board, i, api_url) for i in page],
            "total": len(items),
            "size": len(page),
            "limit": limit,
            "links": {"self": str(request.url)},
            "type": "cursor-list",
        }
        if start + limit < len(items):
            out["cursor"] = str(start + limit)  # confirm at go-live: cursors are opaque
        return JSONResponse(out)

    @app.delete("/v2/boards/{board_id}/frames/{item_id}")
    async def delete_frame(board_id: str, item_id: str, request: Request) -> Response:
        log(request)
        state.delete_item(board_id, item_id, "frame")
        return Response(status_code=204)

    @app.delete("/v2/boards/{board_id}/items/{item_id}")
    async def delete_item(board_id: str, item_id: str, request: Request) -> Response:
        log(request)
        state.delete_item(board_id, item_id)
        return Response(status_code=204)

    # --- test controls (not Miro) ------------------------------------------------------------

    @app.get("/_fake/boards")
    async def fake_boards() -> Response:
        with state.lock:
            return JSONResponse(
                [
                    {
                        "id": b.id,
                        "name": b.name,
                        "copied_from": b.copied_from,
                        "access": b.sharing.get("access"),
                        "items": len(b.items),
                    }
                    for b in state.boards.values()
                ]
            )

    @app.post("/_fake/boards/{board_id}/visitor/sticky_notes")
    async def visitor_sticky(board_id: str, request: Request) -> Response:
        body = await _json(request)
        frame = body.get("frame_id")
        item = state.visitor_adds_sticky_note(
            board_id, str(body.get("content", "An idea")), frame_id=str(frame) if frame else None
        )
        return JSONResponse(item_json(state.board(board_id), item, api_url), status_code=201)

    return app
