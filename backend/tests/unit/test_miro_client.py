"""``MiroClient`` and ``TeamBoards`` against the fake Miro (in-process, no sockets): copying the
template with edit-by-link sharing, frames, the links we build, auth errors, rate limits and
retries. Never the real Miro."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr

from pathcreators.integrations.miro import (
    MiroAuthError,
    MiroClient,
    MiroConfigError,
    MiroNotConfiguredError,
    MiroNotFoundError,
    MiroRateLimitError,
    MiroRequestError,
    MiroSettings,
    MiroUnavailableError,
    TeamBoards,
    TeamRef,
)
from pathcreators.integrations.miro.boards import embed_url, frame_position, view_link
from pathcreators.integrations.miro.client import MiroBoard, board_name
from pathcreators.integrations.miro.runtime import build_team_boards, check_miro_settings
from pathcreators.settings import Environment
from tests.fakes.miro import FakeMiro


class Sleeps:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


@pytest.fixture
def fake() -> FakeMiro:
    return FakeMiro.create()


@pytest.fixture
async def sleeps() -> Sleeps:
    return Sleeps()


@pytest.fixture
async def client(fake: FakeMiro, sleeps: Sleeps) -> AsyncIterator[MiroClient]:
    c = fake.client(sleep=sleeps)
    yield c
    await c.aclose()


def team(name: str = "Lamplight") -> TeamRef:
    return TeamRef(uuid.uuid4(), name, uuid.uuid4(), "Build Night Beirut")


# --- the calls ---------------------------------------------------------------------------------


async def test_copy_board_from_template_shared_for_editing(
    fake: FakeMiro, client: MiroClient
) -> None:
    board = await client.copy_board(
        fake.template.id, name="PathCreators — Lamplight", description="ref", access="edit"
    )
    stored = fake.state.boards[board.id]
    assert stored.copied_from == fake.template.id
    assert stored.sharing["access"] == "edit"
    assert board.sharing_access == "edit"
    assert board.view_link == f"https://miro.com/app/board/{board.id}/"
    # The template's content came along (frames and a sticky note), with new item ids.
    assert len(stored.items) == len(fake.template.items) == 4
    assert not set(stored.items) & set(fake.template.items)
    [put] = fake.state.calls("PUT", "/v2/boards")
    assert put.query == {"copy_from": fake.template.id}
    assert put.body["policy"] == {"sharingPolicy": {"access": "edit"}}


async def test_get_find_and_set_sharing(fake: FakeMiro, client: MiroClient) -> None:
    board = await client.copy_board(fake.template.id, name="PathCreators — Lumen", description="x")
    assert (await client.get_board(board.id)).name == "PathCreators — Lumen"
    found = await client.find_boards("lumen")
    assert [b.id for b in found] == [board.id]
    locked = await client.set_sharing(board.id, "private")
    assert locked.sharing_access == "private"
    assert fake.state.boards[board.id].sharing["access"] == "private"


async def test_frames(fake: FakeMiro, client: MiroClient) -> None:
    board = await client.copy_board(fake.template.id, name="Shared", description="x")
    frame = await client.create_frame(
        board.id, title="Lamplight", x=0, y=0, width=2400, height=1600
    )
    assert (await client.get_frame(board.id, frame.id)).title == "Lamplight"
    titles = [f.title for f in await client.find_frames(board.id)]
    assert titles == ["Problem", "Ideas", "Plan", "Lamplight"]


async def test_not_found_and_bad_token(fake: FakeMiro, client: MiroClient) -> None:
    with pytest.raises(MiroNotFoundError):
        await client.get_board("uXjVnope000=")
    bad = fake.client(token="not-the-token")
    try:
        with pytest.raises(MiroAuthError) as info:
            await bad.get_board(fake.template.id)
        assert info.value.retryable is False
        assert "not-the-token" not in str(info.value)
    finally:
        await bad.aclose()


async def test_refuses_odd_ids(client: MiroClient) -> None:
    with pytest.raises(MiroRequestError):
        await client.get_board("../../v1/users")


# --- rate limits and retries ---------------------------------------------------------------------


async def test_short_rate_limit_is_waited_out_using_the_reset_header(
    fake: FakeMiro, client: MiroClient, sleeps: Sleeps
) -> None:
    fake.fail_next("rate_limit", retry_after=3)
    board = await client.get_board(fake.template.id)
    assert board.id == fake.template.id
    assert len(sleeps.waits) == 1
    assert 1 <= sleeps.waits[0] <= 3.5


async def test_retry_after_header_wins(fake: FakeMiro, client: MiroClient, sleeps: Sleeps) -> None:
    fake.fail_next("rate_limit", retry_after=2, send_retry_after=True)
    await client.get_board(fake.template.id)
    assert sleeps.waits == [2.0]


async def test_long_rate_limit_is_left_to_the_outbox(fake: FakeMiro, client: MiroClient) -> None:
    fake.fail_next("rate_limit", retry_after=120, send_retry_after=True)
    with pytest.raises(MiroRateLimitError) as info:
        await client.get_board(fake.template.id)
    assert info.value.retryable is True
    assert info.value.retry_after == 120


async def test_a_rate_limited_copy_is_retried(fake: FakeMiro, client: MiroClient) -> None:
    """A 429 means Miro did nothing, so even a copy may be sent again."""
    fake.fail_next("rate_limit", method="PUT", retry_after=1, send_retry_after=True)
    await client.copy_board(fake.template.id, name="Copy", description="x")
    assert len(fake.copies()) == 1
    assert len(fake.state.calls("PUT")) == 1  # the 429 never reached the handler


async def test_server_errors_are_retried_for_reads(
    fake: FakeMiro, client: MiroClient, sleeps: Sleeps
) -> None:
    fake.fail_next("server_error", count=2)
    await client.get_board(fake.template.id)
    assert sleeps.waits == [0.5, 1.0]


async def test_server_errors_give_up_after_the_retries(fake: FakeMiro, client: MiroClient) -> None:
    fake.fail_next("server_error", count=3)
    with pytest.raises(MiroUnavailableError) as info:
        await client.get_board(fake.template.id)
    assert info.value.retryable is True


async def test_a_copy_is_not_retried_after_a_server_error(
    fake: FakeMiro, client: MiroClient, sleeps: Sleeps
) -> None:
    """It may have made the board: the caller looks for it on its next attempt instead."""
    fake.fail_next("server_error", method="PUT")
    with pytest.raises(MiroUnavailableError):
        await client.copy_board(fake.template.id, name="Copy", description="x")
    assert sleeps.waits == []


async def test_unreachable_miro_is_retryable() -> None:
    client = MiroClient(
        token="t", api_url="http://127.0.0.1:9", max_retries=1, sleep=Sleeps(), timeout=1
    )
    try:
        with pytest.raises(MiroUnavailableError):
            await client.get_board("uXjVabc1234=")
    finally:
        await client.aclose()


# --- TeamBoards ----------------------------------------------------------------------------------


async def test_team_board_converges(fake: FakeMiro) -> None:
    boards = fake.team_boards()
    try:
        ref = team()
        links = await boards.team_board(ref)
        assert links.embed_url == (
            f"https://miro.com/app/live-embed/{links.board_id}/?embedAutoplay=true"
        )
        assert links.view_link == f"https://miro.com/app/board/{links.board_id}/"
        board = fake.state.boards[links.board_id]
        assert board.name == "PathCreators — Lamplight"
        assert board.description == f"PathCreators team board. Ref: team:{ref.team_id}"
        # Given its id again: reused, nothing copied.
        again = await boards.team_board(ref, board_id=links.board_id)
        assert again == links
        # With no id it always looks first, and finds the board an earlier attempt made.
        found = await boards.team_board(ref)
        assert found.board_id == links.board_id
        assert len(fake.copies()) == 1
        [search] = fake.state.calls("GET", "/v2/boards")[-1:]
        assert search.query["sort"] == "last_created"
        assert search.query["team_id"] == fake.state.team_id
        # Another team with the same name gets its own board.
        other = await boards.team_board(team("Lamplight"))
        assert other.board_id != links.board_id
        # Deleted in Miro: a new one.
        del fake.state.boards[links.board_id]
        fresh = await boards.team_board(ref, board_id=links.board_id)
        assert fresh.board_id != links.board_id
    finally:
        await boards.client.aclose()


async def test_sharing_is_fixed_when_the_copy_comes_back_private(fake: FakeMiro) -> None:
    boards = fake.team_boards()
    try:
        ref = team()
        links = await boards.team_board(ref)
        fake.state.boards[links.board_id].sharing["access"] = "view"
        await boards.team_board(ref, board_id=links.board_id)
        assert fake.state.boards[links.board_id].sharing["access"] == "edit"
        await boards.lock(links.board_id)
        assert fake.state.boards[links.board_id].sharing["access"] == "private"
        await boards.lock("uXjVgone000=")  # already gone is fine
    finally:
        await boards.client.aclose()


async def test_lock_must_be_confirmed(fake: FakeMiro, monkeypatch: pytest.MonkeyPatch) -> None:
    boards = fake.team_boards()
    try:
        links = await boards.team_board(team())
        original = boards.client.update_board

        async def ignores_it(board_id: str, **kw: object) -> MiroBoard:
            board = await original(board_id, description="unchanged")
            return MiroBoard(board.id, board.name, board.description, board.view_link, "edit")

        monkeypatch.setattr(boards.client, "update_board", ignores_it)
        with pytest.raises(MiroRequestError, match="link access is off"):
            await boards.lock(links.board_id)
    finally:
        await boards.client.aclose()


async def test_lookup_follows_every_page(fake: FakeMiro) -> None:
    """The board an earlier attempt made is found even behind 60 newer boards of that name."""
    boards = fake.team_boards()
    try:
        ref = team()
        links = await boards.team_board(ref)
        for _ in range(60):
            fake.state.add_board("PathCreators — Lamplight", "someone else's")
        # The fake lists newest first, so the team's board is on the second page.
        assert (await boards.team_board(ref)).board_id == links.board_id
        offsets = [r.query.get("offset") for r in fake.state.calls("GET", "/v2/boards")]
        assert offsets[-2:] == ["0", "50"]
        assert len(fake.copies()) == 1
    finally:
        await boards.client.aclose()


async def test_replace_copies_the_board_and_retires_the_old_link(fake: FakeMiro) -> None:
    boards = fake.team_boards()
    try:
        ref = team()
        old = await boards.team_board(ref)
        fake.state.visitor_adds_sticky_note(old.board_id, "work")
        new = await boards.replace(ref, old.board_id)
        assert new.board_id != old.board_id
        moved = fake.state.boards[new.board_id]
        assert moved.copied_from == old.board_id
        assert moved.sharing["access"] == "edit"
        assert any(i.data.get("content") == "work" for i in moved.items.values())
        retired = fake.state.boards[old.board_id]
        assert retired.sharing["access"] == "private"
        assert retired.description.endswith(f"Ref: retired-team:{ref.team_id}")
        assert "link turned off" in retired.description
        # Run again for the same old board: the same new board, no second copy.
        assert (await boards.replace(ref, old.board_id)).board_id == new.board_id
        # And the retired board is never found as the team's board again.
        del fake.state.boards[new.board_id]
        assert (await boards.team_board(ref)).board_id not in (old.board_id, new.board_id)
    finally:
        await boards.client.aclose()


async def test_frames_on_a_shared_board(fake: FakeMiro) -> None:
    boards = fake.team_boards()
    try:
        a, b = team("Lamplight"), team("Lumen")
        shared = await boards.shared_board(a)
        la = await boards.team_frame(shared, a, slot=0)
        lb = await boards.team_frame(shared, b, slot=1)
        assert la.board_id == lb.board_id == shared.id
        assert la.frame_id
        assert lb.frame_id
        assert la.frame_id != lb.frame_id
        assert la.embed_url.endswith(f"&moveToWidget={la.frame_id}")
        assert la.view_link.endswith(f"/?moveToWidget={la.frame_id}")
        positions = {
            fake.state.boards[shared.id].items[f].position["x"] for f in (la.frame_id, lb.frame_id)
        }
        assert positions == {0.0, 2800.0}
        frame = fake.state.boards[shared.id].items[la.frame_id]
        assert frame.data["title"] == f"Lamplight [ref {a.team_id}]"
        # No id: found by the team marker (not the title), across item pages.
        for _ in range(60):
            fake.state.add_item(shared.id, "frame", {"title": "Lamplight"})
        again = await boards.team_frame(shared, a, slot=5)
        assert again.frame_id == la.frame_id
        cursors = [
            r.query.get("cursor") for r in fake.state.calls("GET", f"/v2/boards/{shared.id}/items")
        ]
        assert len(cursors) > 1
        # Withdrawn: its contents and the frame go.
        sticky = fake.state.visitor_adds_sticky_note(shared.id, "idea", frame_id=la.frame_id)
        await boards.remove_frame(shared.id, la.frame_id)
        items = fake.state.boards[shared.id].items
        assert la.frame_id not in items
        assert sticky.id not in items
        assert lb.frame_id in items
        await boards.remove_frame(shared.id, la.frame_id)  # already gone is fine
    finally:
        await boards.client.aclose()


def test_links_are_always_miro() -> None:
    odd = MiroBoard("uXjVabc1234=", "n", "d", "javascript:alert(1)", "edit")
    assert view_link(odd) == "https://miro.com/app/board/uXjVabc1234=/"
    assert view_link(odd, "345") == "https://miro.com/app/board/uXjVabc1234=/?moveToWidget=345"
    assert embed_url("uXjV+/b=") == (
        "https://miro.com/app/live-embed/uXjV%2B%2Fb=/?embedAutoplay=true"
    )
    assert frame_position(5) == (2800.0, 2000.0)


def test_board_names_fit_miro() -> None:
    assert board_name("PathCreators", "  Lamp   light ") == "PathCreators — Lamp light"
    long = board_name("PathCreators", "x" * 100)
    assert len(long) == 60
    assert long.endswith("…")


# --- settings ------------------------------------------------------------------------------------


def test_not_configured_without_token_or_template() -> None:
    settings = MiroSettings(miro_access_token=None, miro_template_board_id=None)
    assert settings.missing() == [
        "the secret file miro_access_token",
        "PATHCREATORS_MIRO_TEMPLATE_BOARD_ID",
    ]
    with pytest.raises(MiroNotConfiguredError):
        build_team_boards(settings, Environment.TEST)


async def test_built_from_settings(fake: FakeMiro) -> None:
    boards = build_team_boards(fake.settings(), Environment.TEST)
    assert isinstance(boards, TeamBoards)
    assert boards.template_id == fake.template.id
    await boards.client.aclose()


def test_https_and_team_required_outside_local() -> None:
    check_miro_settings(MiroSettings(miro_api_url="http://127.0.0.1:1"), Environment.LOCAL)
    with pytest.raises(MiroConfigError):
        check_miro_settings(MiroSettings(miro_api_url="http://miro.internal"), Environment.STAGING)

    def with_token(team_id: str | None) -> MiroSettings:
        return MiroSettings(
            miro_access_token=SecretStr("t"),
            miro_api_url="https://api.miro.com",
            miro_team_id=team_id,
        )

    with pytest.raises(MiroConfigError, match="MIRO_TEAM_ID"):
        check_miro_settings(with_token(None), Environment.PRODUCTION)
    check_miro_settings(with_token("345"), Environment.PRODUCTION)
    # Not set up at all: nothing to require yet.
    check_miro_settings(MiroSettings(miro_access_token=None), Environment.STAGING)
    assert MiroSettings().miro_mode_allowed == "board_only"
