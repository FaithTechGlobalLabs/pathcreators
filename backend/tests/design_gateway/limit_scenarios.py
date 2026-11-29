"""Scenarios every design limiter must pass (in memory here, real Redis in
``tests/db/test_design_limits_redis.py``). Each takes a limiter and a way to let time pass."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import pytest

from pathcreators.design_gateway.limits import (
    DesignLimiter,
    DesignLimiterUninitializedError,
    DesignLimits,
    DesignVerdict,
)

Advance = Callable[[float], Awaitable[None]]
Scenario = Callable[[DesignLimiter, Advance], Awaitable[None]]


async def _team(limiter: DesignLimiter, used: int = 0) -> uuid.UUID:
    team = uuid.uuid4()
    await limiter.initialize(team, used)
    return team


async def quota_is_counted_and_refused_at_the_limit(limiter: DesignLimiter, _: Advance) -> None:
    team = await _team(limiter)
    limits = DesignLimits(quota=3, team_per_minute=100, org_per_minute=1000)
    used = [(await limiter.admit(team, limits)).used for _ in range(3)]
    assert used == [1, 2, 3]
    refused = await limiter.admit(team, limits)
    assert refused.verdict is DesignVerdict.QUOTA
    assert refused.used == 3
    assert await limiter.used(team) == 3, "a refusal spends nothing"


async def a_zero_quota_refuses_everything(limiter: DesignLimiter, _: Advance) -> None:
    team = await _team(limiter)
    limits = DesignLimits(quota=0, team_per_minute=100, org_per_minute=1000)
    assert (await limiter.admit(team, limits)).verdict is DesignVerdict.QUOTA


async def a_missing_counter_must_be_seeded(limiter: DesignLimiter, _: Advance) -> None:
    team = uuid.uuid4()
    limits = DesignLimits(quota=5, team_per_minute=100, org_per_minute=1000)
    with pytest.raises(DesignLimiterUninitializedError):
        await limiter.admit(team, limits)
    await limiter.initialize(team, 4)
    await limiter.initialize(team, 0)  # set-if-absent: a second seed never lowers it
    assert (await limiter.admit(team, limits)).used == 5
    assert (await limiter.admit(team, limits)).verdict is DesignVerdict.QUOTA


async def refund_gives_one_back(limiter: DesignLimiter, _: Advance) -> None:
    team = await _team(limiter)
    limits = DesignLimits(quota=1, team_per_minute=100, org_per_minute=1000)
    assert (await limiter.admit(team, limits)).ok
    await limiter.refund(team)
    assert await limiter.used(team) == 0
    await limiter.refund(team)
    assert await limiter.used(team) == 0, "never below zero"
    assert (await limiter.admit(team, limits)).ok


async def team_rate_rolls_over_a_minute(limiter: DesignLimiter, advance: Advance) -> None:
    team = await _team(limiter)
    limits = DesignLimits(quota=100, team_per_minute=2, org_per_minute=1000)
    assert (await limiter.admit(team, limits)).ok
    assert (await limiter.admit(team, limits)).ok
    refused = await limiter.admit(team, limits)
    assert refused.verdict is DesignVerdict.TEAM_RATE
    assert refused.retry_after is not None
    assert 1 <= refused.retry_after <= limiter.window_seconds
    assert await limiter.used(team) == 2
    await advance(limiter.window_seconds + 1)
    assert (await limiter.admit(team, limits)).ok


async def the_workspace_limit_is_shared_by_every_team(
    limiter: DesignLimiter, advance: Advance
) -> None:
    """The licence limit (60 per minute per Mobbin workspace) holds across teams, even when
    each team is well inside its own rate."""
    limits = DesignLimits(quota=100, team_per_minute=2, org_per_minute=5)
    teams = [await _team(limiter) for _ in range(4)]
    verdicts = [(await limiter.admit(team, limits)).verdict for team in teams for _ in range(2)]
    assert verdicts.count(DesignVerdict.OK) == 5
    assert verdicts[5:] == [DesignVerdict.ORG_RATE] * 3
    assert sum([await limiter.used(t) or 0 for t in teams]) == 5, "refusals spend nothing"
    await advance(limiter.window_seconds + 1)
    assert (await limiter.admit(teams[3], limits)).ok


async def a_mobbin_pause_stops_every_team(limiter: DesignLimiter, advance: Advance) -> None:
    limits = DesignLimits(quota=100, team_per_minute=100, org_per_minute=1000)
    team, other = await _team(limiter), await _team(limiter)
    pause = limiter.window_seconds
    await limiter.pause_org(pause)
    paused = await limiter.admit(team, limits)
    assert paused.verdict is DesignVerdict.PAUSED
    assert paused.retry_after is not None
    assert 1 <= paused.retry_after <= pause
    assert (await limiter.admit(other, limits)).verdict is DesignVerdict.PAUSED
    await advance(pause + 1)
    assert (await limiter.admit(team, limits)).ok


async def the_quota_answers_before_the_pause(limiter: DesignLimiter, _: Advance) -> None:
    """A team that is out hears "quota reached" (final), not "try again"."""
    team = await _team(limiter, used=2)
    await limiter.pause_org(30)
    limits = DesignLimits(quota=2, team_per_minute=100, org_per_minute=1000)
    assert (await limiter.admit(team, limits)).verdict is DesignVerdict.QUOTA


SCENARIOS: list[Scenario] = [
    quota_is_counted_and_refused_at_the_limit,
    a_zero_quota_refuses_everything,
    a_missing_counter_must_be_seeded,
    refund_gives_one_back,
    team_rate_rolls_over_a_minute,
    the_workspace_limit_is_shared_by_every_team,
    a_mobbin_pause_stops_every_team,
    the_quota_answers_before_the_pause,
]
