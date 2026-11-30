"""E14.S6 R-26: forged builder tokens can't starve a gateway's database pool.

Anyone on the internet can send ``pcb_…`` tokens of the right shape. Each used to cost two
database sessions (the verifier, then the closed-window check), with no limit, so a flood
held the whole pool and real cache misses waited up to the pool timeout.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from pathcreators.gateway.window.closed import DbClosedTokens
from pathcreators.security.device.lookup import BuilderTokenVerifier, LookupGate
from pathcreators.security.device.tokens import new_builder_token

PEPPER = b"p" * 32


class _NoRows:
    def one_or_none(self) -> None:
        return None


class CountingDb:
    """A database with no tokens at all, that notes how many sessions run at once."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.sessions = 0
        self.open = 0
        self.most_open = 0

    @asynccontextmanager
    async def session(self) -> AsyncIterator[Any]:
        self.sessions += 1
        self.open += 1
        self.most_open = max(self.most_open, self.open)
        try:
            yield self
        finally:
            self.open -= 1

    async def execute(self, statement: Any) -> _NoRows:
        await asyncio.sleep(self.delay)
        return _NoRows()


async def test_a_forged_token_costs_one_query_not_two_and_a_repeat_costs_none() -> None:
    db = CountingDb()
    gate = LookupGate()
    verifier = BuilderTokenVerifier(db.session, PEPPER, gate=gate)
    closed = DbClosedTokens(db.session, pepper=lambda: PEPPER, gate=gate)
    forged = new_builder_token()
    now = datetime.now(UTC)

    assert await verifier.verify(forged) is None
    assert await closed.closed_token(forged, now) is None  # what the token step asks next
    assert db.sessions == 1
    assert await verifier.verify(forged) is None
    assert await closed.closed_token(forged, now) is None
    assert db.sessions == 1


async def test_lookups_never_take_more_than_their_slots() -> None:
    db = CountingDb(delay=0.02)
    verifier = BuilderTokenVerifier(db.session, PEPPER, gate=LookupGate(slots=3))
    results = await asyncio.gather(*(verifier.verify(new_builder_token()) for _ in range(40)))
    assert results == [None] * 40
    assert db.sessions == 40
    assert db.most_open == 3, "a flood holds at most 3 connections; the pool keeps the rest"


def test_the_memory_of_unknown_tokens_is_bounded_and_expires() -> None:
    now = [0.0]
    gate = LookupGate(unknown_seconds=60, max_unknown=3, clock=lambda: now[0])
    for digest in (b"a", b"b", b"c"):
        gate.remember_unknown(digest)
    assert gate.is_unknown(b"a")
    gate.remember_unknown(b"d")  # full: start again rather than grow
    assert not gate.is_unknown(b"a")
    assert gate.is_unknown(b"d")
    now[0] = 61
    assert not gate.is_unknown(b"d")
