"""The in-process retry timer (no database): it keeps chaining, and an earlier retry wins."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest

from pathcreators.outbox import dispatcher


@pytest.fixture
async def fake_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[list[float]]:
    """``drain`` records when it ran; something is always due again 10 ms later."""
    loop = asyncio.get_running_loop()
    runs: list[float] = []

    async def drain(database: Any) -> dispatcher.DispatchReport:
        runs.append(loop.time())
        return dispatcher.DispatchReport()

    async def next_retry_in(database: Any) -> timedelta:
        return timedelta(milliseconds=10)

    monkeypatch.setattr(dispatcher, "drain", drain)
    monkeypatch.setattr(dispatcher, "next_retry_in", next_retry_in)
    yield runs
    await dispatcher.stop_scheduled_retry()


async def test_the_retry_chain_keeps_going(fake_outbox: list[float]) -> None:
    await dispatcher.run_in_process(object())  # type: ignore[arg-type]
    await asyncio.sleep(0.5)
    assert len(fake_outbox) >= 5, "each retry schedules the next one"


async def test_an_earlier_retry_replaces_a_later_one(
    fake_outbox: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing_due(database: Any) -> None:
        return None

    monkeypatch.setattr(dispatcher, "next_retry_in", nothing_due)
    db: Any = object()
    dispatcher._schedule_retry(db, timedelta(seconds=30))
    late = dispatcher._retry_task
    dispatcher._schedule_retry(db, timedelta(milliseconds=10))
    await asyncio.sleep(0.1)
    assert late is not None
    assert late.cancelled()
    assert len(fake_outbox) == 1, "the earlier retry ran"
    # A later request never drops an earlier pending retry.
    dispatcher._schedule_retry(db, timedelta(milliseconds=20))
    early = dispatcher._retry_task
    dispatcher._schedule_retry(db, timedelta(seconds=30))
    assert dispatcher._retry_task is early
    await asyncio.sleep(0.1)
    assert len(fake_outbox) == 2
