"""The commit hook's announcements are held by strong references until they finish (the
event loop keeps only weak ones), then let go."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from pathcreators.gateway.access import revocations


async def test_an_announcement_in_flight_is_kept_alive_until_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = asyncio.Event()

    async def slow_announce(token_ids: Any, **_: Any) -> int:
        await release.wait()
        return len(set(token_ids))

    monkeypatch.setattr(revocations, "announce_ids", slow_announce)
    monkeypatch.setattr(revocations, "get_settings", lambda: SimpleNamespace(redis_url="redis://x"))
    session: Any = SimpleNamespace(info={revocations._KEY: {uuid.uuid4()}})
    revocations._announce_after_commit(session)
    [task] = session.info[revocations._TASKS]
    session.info.clear()  # nobody else holds it now
    assert task in revocations._in_flight
    release.set()
    assert await task == 1
    await asyncio.sleep(0)
    assert task not in revocations._in_flight
