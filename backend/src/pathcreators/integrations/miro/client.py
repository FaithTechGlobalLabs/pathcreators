"""A small async client for the Miro REST API v2: only what team boards need (ADR-007).

=========================================  ==========================================  =======
Call                                       Miro endpoint                               Level
=========================================  ==========================================  =======
``copy_board(template, name, ...)``        ``PUT /v2/boards?copy_from=<id>``           4
``get_board(id)``                          ``GET /v2/boards/{id}``                     1
``find_boards(query)``                     ``GET /v2/boards?query=...&sort=...``       1
``update_board(id, access, description)``  ``PATCH /v2/boards/{id}``                   2
``create_frame(board, title, ...)``        ``POST /v2/boards/{id}/frames``             2
``get_frame(board, frame)``                ``GET /v2/boards/{id}/frames/{item}``       1
``find_frames(board)``                     ``GET /v2/boards/{id}/items?type=frame``    1
``find_children(board, frame)``            ``GET /v2/boards/{id}/items?parent_item_id``  1
``delete_frame(board, frame)``             ``DELETE /v2/boards/{id}/frames/{item}``    3
``delete_item(board, item)``               ``DELETE /v2/boards/{id}/items/{item}``     3
=========================================  ==========================================  =======

Lists follow every page (``offset`` for boards, ``cursor`` for items), up to ``MAX_PAGES``.

References: https://developers.miro.com/reference/copy-board-1,
https://developers.miro.com/reference/rest-api-policy-data-model, .../create-frame-item,
.../get-boards, .../get-items. The shapes we rely on are mirrored by the fake in
``tests/fakes/miro`` (and marked there where they are **to confirm at go-live**).

**Auth.** ``Authorization: Bearer <token>``: the token of PathCreators' own Miro app. A
non-expiring token is assumed; expiring tokens (1 h, rotating refresh) would need a refresh job
(ADR-007 consequences, go-live G-21).

**Rate limits and retries.** Miro answers 429 when the credit budget is spent. A short wait
(``Retry-After``, or ``X-RateLimit-Reset`` as epoch seconds; to confirm at go-live) is waited out
and the request retried; a longer one raises ``MiroRateLimitError`` so the outbox retries the whole
event later. Server errors, timeouts and dropped connections are retried with backoff for reads
and updates. **A copy is never retried after it may have reached Miro** (a server error or a
read timeout could mean the board was made): the caller looks for that board on its next attempt
instead (``find_boards``), so a retry never makes a second board.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote

import httpx2 as httpx
import structlog

from pathcreators.integrations.miro.errors import (
    MiroAuthError,
    MiroError,
    MiroForbiddenError,
    MiroNotFoundError,
    MiroRateLimitError,
    MiroRequestError,
    MiroUnavailableError,
)

log = structlog.get_logger(__name__)

Access = Literal["private", "view", "comment", "edit"]
"""``policy.sharingPolicy.access``: what *anyone with the board link* may do."""

ID_PATTERN = re.compile(r"^[A-Za-z0-9_=+\-]{1,64}$")
"""Board ids look like ``uXjVOD7DAx0=``; item ids are long numbers. Anything else is refused,
because ids end up in URLs we build and show."""

BOARD_NAME_MAX = 60
"""Miro: a board name is 1-60 characters."""

PAGE_SIZE = 50
MAX_PAGES = 20
"""Lists stop after 1,000 entries: far more boards or frames than one event has."""


@dataclass(frozen=True)
class MiroBoard:
    id: str
    name: str
    description: str
    view_link: str
    sharing_access: str | None
    """``policy.sharingPolicy.access`` as Miro reports it (``None`` if it didn't say)."""


@dataclass(frozen=True)
class MiroFrame:
    id: str
    title: str


def _check_id(value: object, what: str) -> str:
    text = str(value) if isinstance(value, str | int) else ""
    if not ID_PATTERN.match(text):
        raise MiroRequestError(f"Miro returned an unexpected {what} id")
    return text


def _path_id(value: str) -> str:
    """An id as one path segment (``=`` is fine in a path; ``/`` and ``+`` are encoded)."""
    return quote(_check_id(value, "board"), safe="=")


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _board(body: Mapping[str, Any]) -> MiroBoard:
    access = _object(_object(body.get("policy")).get("sharingPolicy")).get("access")
    return MiroBoard(
        id=_check_id(body.get("id"), "board"),
        name=str(body.get("name") or ""),
        description=str(body.get("description") or ""),
        view_link=str(body.get("viewLink") or ""),
        sharing_access=str(access) if isinstance(access, str) else None,
    )


def _frame(body: Mapping[str, Any]) -> MiroFrame:
    title = _object(body.get("data")).get("title")
    return MiroFrame(id=_check_id(body.get("id"), "frame"), title=str(title or ""))


def board_name(prefix: str, title: str) -> str:
    """``<prefix> — <title>``, cut to Miro's 60 characters."""
    name = f"{prefix} — {' '.join(title.split())}"
    return name if len(name) <= BOARD_NAME_MAX else name[: BOARD_NAME_MAX - 1].rstrip() + "…"


class MiroClient:
    """One per process (it holds a connection pool). Every method may raise ``MiroError``."""

    mode = "api"

    def __init__(
        self,
        *,
        token: str,
        api_url: str,
        timeout: float = 10.0,
        max_retries: int = 2,
        max_retry_wait: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=api_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "PathCreators",
            },
        )
        self._max_retries = max_retries
        self._max_wait = max_retry_wait
        self._sleep = sleep
        self._clock = clock

    async def aclose(self) -> None:
        await self._http.aclose()

    # --- boards ------------------------------------------------------------------------------

    async def copy_board(
        self,
        template_id: str,
        *,
        name: str,
        description: str,
        team_id: str | None = None,
        access: Access = "edit",
    ) -> MiroBoard:
        """Copy ``template_id`` into a new board shared as ``access`` for anyone with the link."""
        body: dict[str, Any] = {
            "name": name[:BOARD_NAME_MAX],
            "description": description,
            "policy": {"sharingPolicy": {"access": access}},
        }
        if team_id:
            body["teamId"] = team_id
        data = await self._request(
            "PUT",
            "/v2/boards",
            params={"copy_from": _check_id(template_id, "template board")},
            json=body,
            replay_safe=False,
        )
        return _board(data)

    async def get_board(self, board_id: str) -> MiroBoard:
        return _board(await self._request("GET", f"/v2/boards/{_path_id(board_id)}"))

    async def find_boards(self, query: str, *, team_id: str | None = None) -> list[MiroBoard]:
        """Boards whose name contains ``query``, newest first (Miro's search, every page).
        Miro's search index may lag behind a board copied seconds ago: to confirm at go-live."""
        params: dict[str, str | int] = {
            "query": query[:500],
            "limit": PAGE_SIZE,
            "sort": "last_created",
        }
        if team_id:
            params["team_id"] = team_id
        boards: list[MiroBoard] = []
        for page in range(MAX_PAGES):
            data = await self._request(
                "GET", "/v2/boards", params={**params, "offset": page * PAGE_SIZE}
            )
            items = data.get("data")
            batch = (
                [_board(b) for b in items if isinstance(b, dict)] if isinstance(items, list) else []
            )
            boards.extend(batch)
            total = data.get("total")
            if len(batch) < PAGE_SIZE or (isinstance(total, int) and len(boards) >= total):
                break
        return boards

    async def update_board(
        self, board_id: str, *, access: Access | None = None, description: str | None = None
    ) -> MiroBoard:
        """Change what anyone with the link may do (``private`` turns link access off), and/or
        the description."""
        body: dict[str, Any] = {}
        if access is not None:
            body["policy"] = {"sharingPolicy": {"access": access}}
        if description is not None:
            body["description"] = description
        data = await self._request("PATCH", f"/v2/boards/{_path_id(board_id)}", json=body)
        return _board(data)

    async def set_sharing(self, board_id: str, access: Access) -> MiroBoard:
        return await self.update_board(board_id, access=access)

    # --- frames ------------------------------------------------------------------------------

    async def create_frame(
        self, board_id: str, *, title: str, x: float, y: float, width: float, height: float
    ) -> MiroFrame:
        data = await self._request(
            "POST",
            f"/v2/boards/{_path_id(board_id)}/frames",
            json={
                "data": {"title": title, "format": "custom", "type": "freeform"},
                "style": {"fillColor": "#ffffff"},
                "position": {"x": x, "y": y, "origin": "center"},
                "geometry": {"width": width, "height": height},
            },
            replay_safe=False,
        )
        return _frame(data)

    async def get_frame(self, board_id: str, frame_id: str) -> MiroFrame:
        path = f"/v2/boards/{_path_id(board_id)}/frames/{quote(_check_id(frame_id, 'frame'))}"
        return _frame(await self._request("GET", path))

    async def _items(self, board_id: str, params: dict[str, str | int]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            page = {**params, "limit": PAGE_SIZE, **({"cursor": cursor} if cursor else {})}
            data = await self._request("GET", f"/v2/boards/{_path_id(board_id)}/items", params=page)
            items = data.get("data")
            if isinstance(items, list):
                out.extend(i for i in items if isinstance(i, dict))
            next_cursor = data.get("cursor")
            if not isinstance(next_cursor, str) or not next_cursor:
                break
            cursor = next_cursor
        return out

    async def find_frames(self, board_id: str) -> list[MiroFrame]:
        """Every frame on a board."""
        return [_frame(i) for i in await self._items(board_id, {"type": "frame"})]

    async def find_children(self, board_id: str, frame_id: str) -> list[str]:
        """The ids of every item inside a frame."""
        items = await self._items(board_id, {"parent_item_id": _check_id(frame_id, "frame")})
        return [_check_id(i.get("id"), "item") for i in items]

    async def delete_frame(self, board_id: str, frame_id: str) -> None:
        path = f"/v2/boards/{_path_id(board_id)}/frames/{quote(_check_id(frame_id, 'frame'))}"
        await self._request("DELETE", path)

    async def delete_item(self, board_id: str, item_id: str) -> None:
        path = f"/v2/boards/{_path_id(board_id)}/items/{quote(_check_id(item_id, 'item'))}"
        await self._request("DELETE", path)

    # --- transport ---------------------------------------------------------------------------

    def _retry_after(self, response: httpx.Response) -> float:
        header = response.headers.get("retry-after")
        if header:
            try:
                return max(0.0, float(header))
            except ValueError:
                pass
        reset = response.headers.get("x-ratelimit-reset")
        if reset:
            try:
                return max(0.0, float(reset) - self._clock())
            except ValueError:
                pass
        return 1.0

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        json: Any = None,
        replay_safe: bool = True,
    ) -> dict[str, Any]:
        """Send with retries. ``replay_safe=False`` (copying, creating) is retried only when Miro
        certainly didn't act: a 429, or a connection that never opened."""
        attempt = 0
        while True:
            last = attempt >= self._max_retries
            try:
                response = await self._http.request(method, path, params=params, json=json)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if last:
                    raise MiroUnavailableError("Miro can't be reached") from exc
                await self._sleep(self._backoff(attempt))
                attempt += 1
                continue
            except httpx.TransportError as exc:  # read timeout, connection dropped mid-way
                if last or not replay_safe:
                    raise MiroUnavailableError("Miro didn't answer in time") from exc
                await self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            status = response.status_code
            if status == 429:
                wait = self._retry_after(response)
                log.info("miro.rate_limited", path=_safe_path(path), retry_after=wait)
                if last or wait > self._max_wait:
                    raise MiroRateLimitError(wait)
                await self._sleep(wait)
                attempt += 1
                continue
            if status >= 500:
                if last or not replay_safe:
                    raise MiroUnavailableError(f"Miro had a server error ({status})", status=status)
                await self._sleep(self._backoff(attempt))
                attempt += 1
                continue
            if status >= 400:
                raise _client_error(response)
            if status == 204 or not response.content:
                return {}
            try:
                body = response.json()
            except ValueError as exc:
                raise MiroRequestError("Miro sent an answer we can't read", status=status) from exc
            return body if isinstance(body, dict) else {}

    @staticmethod
    def _backoff(attempt: int) -> float:
        return float(min(0.5 * 2**attempt, 4.0))


def _safe_path(path: str) -> str:
    """The endpoint without ids, for logs."""
    return re.sub(r"/v2/boards/[^/]+", "/v2/boards/{id}", path)


def _client_error(response: httpx.Response) -> MiroError:
    status = response.status_code
    code: str | None = None
    try:
        body = response.json()
        if isinstance(body, dict) and body.get("code") is not None:
            code = str(body["code"])[:40]
    except ValueError:
        pass
    suffix = f" ({code})" if code else ""
    if status == 401:
        return MiroAuthError(
            f"Miro didn't accept the token{suffix}: check miro_access_token",
            status=status,
            code=code,
        )
    if status == 403:
        return MiroForbiddenError(
            f"The Miro app may not do this{suffix}: check its scopes and the Miro plan",
            status=status,
            code=code,
        )
    if status == 404:
        return MiroNotFoundError(
            f"Miro can't find that board or item{suffix}", status=status, code=code
        )
    return MiroRequestError(
        f"Miro refused the request ({status}){suffix}", status=status, code=code
    )
