"""The in-memory quota store follows the same rules as the Redis one (E06.S3.T3)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from pathcreators.gateway.quota.store import MemoryQuotaStore, QuotaStore
from tests.gateway.quota_scenarios import SCENARIOS, Clock


def memory(clock: Clock) -> QuotaStore:
    return MemoryQuotaStore(clock)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_memory_store(
    scenario: Callable[[Callable[[Clock], QuotaStore]], Awaitable[None]],
) -> None:
    await scenario(memory)
