"""The in-memory design limiter follows the same rules as the Redis one (E10.S1.T3, T4)."""

from __future__ import annotations

import pytest

from pathcreators.design_gateway.limits import MemoryDesignLimiter
from tests.design_gateway.limit_scenarios import SCENARIOS, Scenario


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    async def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_memory_limiter(scenario: Scenario) -> None:
    clock = Clock()
    await scenario(MemoryDesignLimiter(clock), clock.advance)
