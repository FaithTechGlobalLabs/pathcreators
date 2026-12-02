"""The team page's Miro liveness check (security review #5): bounded, single-flight, and a
failure is remembered briefly and shown as "the board is there" (never a hang or a false
alarm)."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest

from pathcreators.api import team_boards as boards_api
from pathcreators.integrations.miro import MiroUnavailableError


class SlowMiro:
    def __init__(self, delay: float = 0.0, error: Exception | None = None) -> None:
        self.calls = 0
        self.delay = delay
        self.error = error

    async def get_board(self, board_id: str) -> Any:
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(id=board_id, sharing_access="edit")


def _row(board_id: str) -> Any:
    return SimpleNamespace(mode="board", miro_board_id=board_id)


@pytest.fixture
def miro(monkeypatch: pytest.MonkeyPatch) -> SlowMiro:
    fake = SlowMiro()
    monkeypatch.setattr(boards_api, "team_boards", lambda: SimpleNamespace(client=fake))
    monkeypatch.setattr(boards_api, "BOARD_CHECK_TIMEOUT", 0.2, raising=False)
    boards_api.forget_board_checks()
    return fake


async def test_a_slow_miro_never_holds_the_page(miro: SlowMiro) -> None:
    miro.delay = 5.0
    started = time.monotonic()
    assert await boards_api._board_gone(_row("slow")) is False  # unknown: show the board
    assert time.monotonic() - started < 1.0


async def test_a_failed_check_is_remembered_briefly(miro: SlowMiro) -> None:
    miro.error = MiroUnavailableError("down")
    assert await boards_api._board_gone(_row("down")) is False
    assert await boards_api._board_gone(_row("down")) is False
    assert miro.calls == 1  # not asked again by every page load


async def test_page_loads_at_once_share_one_check(miro: SlowMiro) -> None:
    miro.delay = 0.05
    answers = await asyncio.gather(*[boards_api._board_gone(_row("busy")) for _ in range(5)])
    assert answers == [False] * 5
    assert miro.calls == 1
