"""InProcessRunner: queueing locks, serial locks, scheduling, isolation of failing jobs."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from pathcreators.orchestrator.framework.runner import InProcessRunner, UnknownJobError


@pytest.fixture
async def runner() -> AsyncIterator[InProcessRunner]:
    r = InProcessRunner(concurrency=4, job_timeout=2.0)
    yield r
    await r.stop()


async def test_runs_jobs_with_payload(runner: InProcessRunner) -> None:
    seen: list[dict[str, Any]] = []

    async def job(payload: dict[str, Any]) -> None:
        seen.append(payload)

    runner.register("t.job", job)
    await runner.start()
    await runner.defer("t.job", {"n": 1})
    await runner.defer("t.job", {"n": 2})
    await runner.wait_idle(5)
    assert sorted(p["n"] for p in seen) == [1, 2]


async def test_queueing_lock_keeps_one_waiting_job(runner: InProcessRunner) -> None:
    seen: list[int] = []

    async def job(payload: dict[str, Any]) -> None:
        seen.append(payload["n"])

    runner.register("t.job", job)
    for n in range(5):
        await runner.defer("t.job", {"n": n}, lock="team-a")
    assert len(runner.queued()) == 1
    await runner.start()
    await runner.wait_idle(5)
    assert seen == [0]


async def test_earlier_run_at_wins_for_the_same_lock(runner: InProcessRunner) -> None:
    async def job(payload: dict[str, Any]) -> None:
        return None

    runner.register("t.job", job)
    later = datetime.now(UTC) + timedelta(hours=1)
    await runner.defer("t.job", {"which": "later"}, lock="x", run_at=later)
    await runner.defer("t.job", {"which": "now"}, lock="x")
    await runner.defer("t.job", {"which": "later-again"}, lock="x", run_at=later)
    assert runner.queued() == [("t.job", {"which": "now"})]


async def test_same_lock_never_runs_concurrently(runner: InProcessRunner) -> None:
    running = 0
    peak = 0
    release = asyncio.Event()

    async def job(payload: dict[str, Any]) -> None:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await release.wait()
        running -= 1

    runner.register("t.job", job)
    await runner.start()
    await runner.defer("t.job", {}, lock="team-a")
    await asyncio.sleep(0.05)
    # A job deferred while the first runs is queued (not merged with the running one) ...
    await runner.defer("t.job", {}, lock="team-a")
    await asyncio.sleep(0.05)
    assert peak == 1
    release.set()
    await runner.wait_idle(5)
    # ... and runs after it.
    assert peak == 1


async def test_a_failing_or_hanging_job_does_not_stop_others(runner: InProcessRunner) -> None:
    done: list[str] = []

    async def boom(payload: dict[str, Any]) -> None:
        raise RuntimeError("team b is broken")

    async def hang(payload: dict[str, Any]) -> None:
        await asyncio.sleep(60)

    async def ok(payload: dict[str, Any]) -> None:
        done.append(payload["team"])

    runner.register("t.boom", boom)
    runner.register("t.hang", hang)
    runner.register("t.ok", ok)
    await runner.start()
    await runner.defer("t.boom", {}, lock="b")
    await runner.defer("t.hang", {}, lock="c")
    for team in ("a", "d", "e"):
        await runner.defer("t.ok", {"team": team}, lock=team)
    await runner.wait_idle(10)
    assert sorted(done) == ["a", "d", "e"]


async def test_scheduled_job_runs_later(runner: InProcessRunner) -> None:
    ran = asyncio.Event()

    async def job(payload: dict[str, Any]) -> None:
        ran.set()

    runner.register("t.job", job)
    await runner.start()
    await runner.defer("t.job", {}, run_at=datetime.now(UTC) + timedelta(milliseconds=200))
    await asyncio.sleep(0.05)
    assert not ran.is_set()
    await asyncio.wait_for(ran.wait(), 2)


async def test_periodic_job(runner: InProcessRunner) -> None:
    count = 0

    async def tick(payload: dict[str, Any]) -> None:
        nonlocal count
        count += 1

    runner.register("t.tick", tick, every=0.05)
    await runner.start()
    await asyncio.sleep(0.3)
    assert count >= 3


async def test_unknown_and_duplicate_jobs_are_refused(runner: InProcessRunner) -> None:
    async def job(payload: dict[str, Any]) -> None:
        return None

    runner.register("t.job", job)
    with pytest.raises(ValueError, match="already registered"):
        runner.register("t.job", job)
    with pytest.raises(UnknownJobError):
        await runner.defer("t.nope", {})
    with pytest.raises(ValueError, match="concurrency"):
        InProcessRunner(concurrency=0)
