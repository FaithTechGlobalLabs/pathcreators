"""The fake Miro answers in Miro's documented v2 shapes and enforces what real Miro enforces
(as far as the public reference says), so tests that pass against it mean something."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx2 as httpx
import pytest

from tests.fakes.miro import FakeMiro

BOARD_KEYS = {
    "id",
    "type",
    "name",
    "description",
    "links",
    "createdAt",
    "createdBy",
    "modifiedAt",
    "modifiedBy",
    "owner",
    "currentUserMembership",
    "policy",
    "team",
    "viewLink",
}
ITEM_KEYS = {
    "id",
    "type",
    "data",
    "style",
    "position",
    "geometry",
    "createdAt",
    "createdBy",
    "modifiedAt",
    "modifiedBy",
    "links",
}


@pytest.fixture
def fake() -> FakeMiro:
    return FakeMiro.create()


@pytest.fixture
async def http(fake: FakeMiro) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fake.app),
        base_url=fake.api_url,
        headers={"Authorization": f"Bearer {fake.token}"},
    ) as client:
        yield client


async def _copy(http: httpx.AsyncClient, fake: FakeMiro, **body: Any) -> httpx.Response:
    return await http.put(f"/v2/boards?copy_from={fake.template.id}", json=body)


async def test_board_shape(http: httpx.AsyncClient, fake: FakeMiro) -> None:
    response = await _copy(http, fake, name="Team", policy={"sharingPolicy": {"access": "edit"}})
    assert response.status_code == 201
    board = response.json()
    assert set(board) == BOARD_KEYS
    assert board["type"] == "board"
    assert set(board["policy"]) == {"permissionsPolicy", "sharingPolicy"}
    assert set(board["policy"]["sharingPolicy"]) == {
        "access",
        "inviteToAccountAndBoardLinkAccess",
        "organizationAccess",
        "teamAccess",
    }
    assert board["policy"]["sharingPolicy"]["access"] == "edit"
    assert board["viewLink"].startswith("https://miro.com/app/board/")
    for header in ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset"):
        assert header in response.headers


async def test_lists_and_items(http: httpx.AsyncClient, fake: FakeMiro) -> None:
    listing = (await http.get("/v2/boards", params={"query": "template"})).json()
    assert listing["type"] == "list"
    assert {"data", "total", "size", "offset", "limit", "links"} <= set(listing)
    items = (
        await http.get(f"/v2/boards/{fake.template.id}/items", params={"type": "frame"})
    ).json()
    assert items["type"] == "cursor-list"
    assert len(items["data"]) == 3
    assert set(items["data"][0]) == ITEM_KEYS
    frame = await http.post(
        f"/v2/boards/{fake.template.id}/frames",
        json={"data": {"title": "T", "format": "custom", "type": "freeform"}},
    )
    assert frame.status_code == 201
    assert frame.json()["type"] == "frame"


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"name": ""}, 400),
        ({"name": "x" * 61}, 400),
        ({"policy": {"sharingPolicy": {"access": "everyone"}}}, 400),
        ({"teamId": "999"}, 403),
    ],
)
async def test_copy_validation(
    http: httpx.AsyncClient, fake: FakeMiro, body: dict[str, Any], status: int
) -> None:
    response = await _copy(http, fake, **body)
    assert response.status_code == status
    assert set(response.json()) == {"status", "code", "message", "type"}


async def test_unknown_template_and_missing_token(http: httpx.AsyncClient, fake: FakeMiro) -> None:
    assert (await http.put("/v2/boards?copy_from=uXjVnope000=", json={})).status_code == 404
    anonymous = await http.get(f"/v2/boards/{fake.template.id}", headers={"Authorization": ""})
    assert anonymous.status_code == 401
    assert anonymous.json()["type"] == "error"


async def test_visitors_edit_only_when_anyone_with_the_link_can(
    http: httpx.AsyncClient, fake: FakeMiro
) -> None:
    board = (await _copy(http, fake, name="Team")).json()
    sticky = f"/_fake/boards/{board['id']}/visitor/sticky_notes"
    assert (await http.post(sticky, json={"content": "idea"})).status_code == 403
    await http.patch(
        f"/v2/boards/{board['id']}", json={"policy": {"sharingPolicy": {"access": "edit"}}}
    )
    added = await http.post(sticky, json={"content": "idea"})
    assert added.status_code == 201
    assert added.json()["data"]["content"] == "idea"
