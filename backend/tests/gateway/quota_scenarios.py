"""The quota store's rules, written once and run against both stores: in memory
(``tests/unit/test_quota_store.py``) and Redis (``tests/db/test_quota_redis.py``), so the Lua
scripts and the Python twin can't drift apart."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import pytest

from pathcreators.gateway.quota.store import (
    Limits,
    QuotaStore,
    QuotaUninitializedError,
    Usage,
    Verdict,
)


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


StoreFactory = Callable[[Clock], QuotaStore]

LIMITS = Limits(
    budget_micros=10_000,
    token_limit=100_000,
    request_limit=1_000,
    rate_per_minute=60,  # one per second
    burst=3,
    max_concurrent=5,
    lease_seconds=600,
    min_reservation_micros=100,
    max_reservation_micros=5_000,
)


async def fresh(store: QuotaStore, usage: Usage | None = None) -> uuid.UUID:
    team = uuid.uuid4()
    await store.initialize(team, usage or Usage())
    return team


async def counters_must_be_seeded_first(make: StoreFactory) -> None:
    store = make(Clock())
    team = uuid.uuid4()
    with pytest.raises(QuotaUninitializedError):
        await store.admit(team, LIMITS)
    with pytest.raises(QuotaUninitializedError):
        await store.settle(team, None, cost_micros=5, tokens=1)
    await store.initialize(team, Usage(used_micros=7, used_tokens=8, used_requests=2))
    await store.initialize(team, Usage())  # never overwrites live counters
    assert (await store.usage(team)) == Usage(7, 8, 2, 0, 0)


async def admits_then_settles_with_the_real_cost(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    a = await store.admit(team, LIMITS)
    assert a.verdict is Verdict.OK
    assert a.lease
    assert a.usage.in_flight == 1
    assert a.usage.reserved_micros == LIMITS.min_reservation_micros
    assert a.usage.used_requests == 1
    live = await store.settle(team, a.lease, cost_micros=1234, tokens=150)
    assert live == Usage(1234, 150, 1, 0, 0)
    # The next reservation is the team's average cost per request.
    b = await store.admit(team, LIMITS)
    assert b.usage.reserved_micros == 1234


async def token_bucket_refills_at_the_rate(make: StoreFactory) -> None:
    clock = Clock()
    store = make(clock)
    team = await fresh(store)
    for _ in range(LIMITS.burst):
        a = await store.admit(team, LIMITS)
        assert a.ok
        await store.settle(team, a.lease, cost_micros=1, tokens=1)
    limited = await store.admit(team, LIMITS)
    assert limited.verdict is Verdict.RATE
    assert limited.retry_after == 1
    assert limited.lease is None
    clock.now += 1.0
    assert (await store.admit(team, LIMITS)).ok
    assert (await store.admit(team, LIMITS)).verdict is Verdict.RATE


async def concurrency_is_capped(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    roomy = Limits(**{**LIMITS.__dict__, "burst": 100, "rate_per_minute": 6000})
    leases = [(await store.admit(team, roomy)).lease for _ in range(roomy.max_concurrent)]
    assert all(leases)
    busy = await store.admit(team, roomy)
    assert busy.verdict is Verdict.CONCURRENCY
    assert busy.retry_after
    await store.settle(team, leases[0], cost_micros=0, tokens=0)
    assert (await store.admit(team, roomy)).ok


async def leases_expire_when_never_settled(make: StoreFactory) -> None:
    clock = Clock()
    store = make(clock)
    team = await fresh(store)
    roomy = Limits(**{**LIMITS.__dict__, "burst": 100, "lease_seconds": 60})
    for _ in range(roomy.max_concurrent):
        assert (await store.admit(team, roomy)).ok
    assert (await store.admit(team, roomy)).verdict is Verdict.CONCURRENCY
    clock.now += 61  # a crashed replica's leases run out, with their reservations
    a = await store.admit(team, roomy)
    assert a.ok
    assert a.usage.in_flight == 1
    assert a.usage.reserved_micros == roomy.min_reservation_micros


async def budget_used_up_refuses_without_spending_the_bucket(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store, Usage(used_micros=LIMITS.budget_micros))
    for _ in range(LIMITS.burst + 2):
        assert (await store.admit(team, LIMITS)).verdict is Verdict.BUDGET
    more = Limits(**{**LIMITS.__dict__, "budget_micros": LIMITS.budget_micros * 2})
    for _ in range(LIMITS.burst):  # the bucket is still full once the budget is raised
        a = await store.admit(team, more)
        assert a.ok
        await store.settle(team, a.lease, cost_micros=1, tokens=1)


async def token_and_request_limits_apply(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store, Usage(used_tokens=LIMITS.token_limit))
    assert (await store.admit(team, LIMITS)).verdict is Verdict.TOKENS
    team = await fresh(store, Usage(used_requests=LIMITS.request_limit))
    assert (await store.admit(team, LIMITS)).verdict is Verdict.REQUESTS


async def reservations_hold_back_the_last_of_the_budget(make: StoreFactory) -> None:
    """The overshoot bound: near the limit, in-flight reservations count as spent."""
    store = make(Clock())
    team = await fresh(store, Usage(used_micros=9_000, used_requests=3))  # average 3000
    roomy = Limits(**{**LIMITS.__dict__, "burst": 100})
    first = await store.admit(team, roomy)
    assert first.ok
    assert first.usage.reserved_micros == 3_000
    held = await store.admit(team, roomy)
    assert held.verdict is Verdict.BUDGET_RESERVED
    assert held.retry_after
    # The first one finishes cheaper than expected: the rest of the budget is free again.
    await store.settle(team, first.lease, cost_micros=500, tokens=10)
    assert (await store.admit(team, roomy)).ok


async def count_tokens_checks_without_counting(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    for _ in range(LIMITS.burst):
        a = await store.admit(team, LIMITS, consume=False)
        assert a.ok
        assert a.lease is None
    assert (await store.usage(team)) == Usage(0, 0, 0, 0, 0)
    spent = await fresh(store, Usage(used_micros=LIMITS.budget_micros))
    assert (await store.admit(spent, LIMITS, consume=False)).verdict is Verdict.BUDGET


async def count_tokens_has_its_own_bucket_per_team(make: StoreFactory) -> None:
    """F-02: count_tokens reaches the shared upstream pool, so a loop of it is rate limited
    per team, in a bucket of its own: it neither spends nor is spent by model calls."""
    clock = Clock()
    store = make(clock)
    team, other = await fresh(store), await fresh(store)
    for _ in range(LIMITS.burst):
        assert (await store.admit(team, LIMITS, consume=False)).ok
    limited = await store.admit(team, LIMITS, consume=False)
    assert limited.verdict is Verdict.RATE
    assert limited.retry_after == 1
    assert limited.lease is None
    # Model calls still have their whole burst, and another team is untouched.
    for _ in range(LIMITS.burst):
        a = await store.admit(team, LIMITS)
        assert a.ok
        await store.settle(team, a.lease, cost_micros=1, tokens=1)
    assert (await store.admit(other, LIMITS, consume=False)).ok
    # Model calls used up don't block count_tokens once its own bucket refills.
    assert (await store.admit(team, LIMITS)).verdict is Verdict.RATE
    clock.now += 1.0
    assert (await store.admit(team, LIMITS, consume=False)).ok
    assert (await store.admit(team, LIMITS, consume=False)).verdict is Verdict.RATE
    live = await store.usage(team)
    assert live is not None
    assert live.used_requests == LIMITS.burst


async def settling_without_a_lease_still_counts_the_cost(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    live = await store.settle(team, None, cost_micros=40, tokens=4)
    assert live.used_micros == 40
    assert live.used_tokens == 4


async def top_up_sets_the_reservation_to_the_model_estimate(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    roomy = Limits(**{**LIMITS.__dict__, "burst": 100, "min_reservation_micros": 4_000})
    a = await store.admit(team, roomy)  # a conservative admission reservation
    assert a.reservation == 4_000
    assert a.lease is not None
    # The model turns out cheap: the reservation goes down (not below the min) ...
    assert await store.top_up(team, a.lease, 50, LIMITS) == LIMITS.min_reservation_micros
    # ... or up, within the max.
    assert await store.top_up(team, a.lease, 10**9, LIMITS) == LIMITS.max_reservation_micros
    live = await store.usage(team)
    assert live is not None
    assert live.reserved_micros == LIMITS.max_reservation_micros
    await store.settle(team, a.lease, cost_micros=0, tokens=0)
    assert await store.top_up(team, a.lease, 500, LIMITS) == 0, "a settled lease is gone"


async def top_up_never_goes_below_the_team_average(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store, Usage(used_micros=4_000, used_requests=2))  # average 2000
    a = await store.admit(team, LIMITS)
    assert a.lease is not None
    assert await store.top_up(team, a.lease, 150, LIMITS) == 2_000


async def renew_keeps_a_long_stream_in_flight(make: StoreFactory) -> None:
    clock = Clock()
    store = make(clock)
    team = await fresh(store)
    short = Limits(**{**LIMITS.__dict__, "lease_seconds": 120, "burst": 100, "max_concurrent": 1})
    a = await store.admit(team, short)
    assert a.lease is not None
    clock.now += 100
    assert await store.renew(team, a.lease, 120)
    clock.now += 100  # 200 s after admission: alive thanks to the renewal
    assert (await store.admit(team, short)).verdict is Verdict.CONCURRENCY
    clock.now += 121  # no renewal: the crashed replica's place is freed
    assert not await store.renew(team, a.lease, 120)
    assert (await store.admit(team, short)).ok


async def requests_no_upstream_served_are_given_back(make: StoreFactory) -> None:
    store = make(Clock())
    team = await fresh(store)
    a = await store.admit(team, LIMITS)
    live = await store.settle(team, a.lease, cost_micros=0, tokens=0, refund=True)
    assert live.used_requests == 0
    # Without a lease (refused before the quota step) nothing is given back.
    b = await store.admit(team, LIMITS)
    await store.settle(team, b.lease, cost_micros=1, tokens=1)
    live = await store.settle(team, None, cost_micros=0, tokens=0, refund=True)
    assert live.used_requests == 1


SCENARIOS: list[Callable[[StoreFactory], Awaitable[None]]] = [
    counters_must_be_seeded_first,
    admits_then_settles_with_the_real_cost,
    token_bucket_refills_at_the_rate,
    concurrency_is_capped,
    leases_expire_when_never_settled,
    budget_used_up_refuses_without_spending_the_bucket,
    token_and_request_limits_apply,
    reservations_hold_back_the_last_of_the_budget,
    count_tokens_checks_without_counting,
    count_tokens_has_its_own_bucket_per_team,
    settling_without_a_lease_still_counts_the_cost,
    top_up_sets_the_reservation_to_the_model_estimate,
    top_up_never_goes_below_the_team_average,
    renew_keeps_a_long_stream_in_flight,
    requests_no_upstream_served_are_given_back,
]
