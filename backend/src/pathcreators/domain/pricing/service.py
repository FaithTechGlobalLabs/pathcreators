"""Read and change model prices.

* ``DbPriceSource``: the gateway's view of ``model_prices``, refreshed in the background every
  ``ttl_seconds`` (60 s), so a new price applies within a minute without a deploy, and
  pricing never waits on the database. If the table can't be read it keeps the last good
  book (or the built-in defaults), never failing a request over prices.
* ``add_price``: a new row (with an audit entry). Prices are never edited in place.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from decimal import Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.pricing.models import ModelPriceRow
from pathcreators.domain.pricing.prices import DEFAULT_PRICE_BOOK, PriceBook

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


async def list_prices(db: AsyncSession, *, withdrawn: bool = False) -> list[ModelPriceRow]:
    """Price rows; ``withdrawn=True`` includes the withdrawn ones (history screens)."""
    query = select(ModelPriceRow).order_by(
        ModelPriceRow.model, ModelPriceRow.upstream, ModelPriceRow.effective_from
    )
    if not withdrawn:
        query = query.where(ModelPriceRow.withdrawn_at.is_(None))
    rows = await db.execute(query)
    return list(rows.scalars())


async def load_price_book(db: AsyncSession) -> PriceBook:
    return PriceBook(row.price() for row in await list_prices(db))


async def add_price(
    db: AsyncSession,
    *,
    model: str,
    input_usd: Decimal,
    output_usd: Decimal,
    cache_write_usd: Decimal | None = None,
    cache_read_usd: Decimal | None = None,
    effective_from: datetime,
    upstream: str = "*",
    note: str | None = None,
    actor: audit.Actor,
) -> ModelPriceRow:
    """Add a price row. Cache prices default to Anthropic's ratios (1.25x and 0.1x input)."""
    for value in (input_usd, output_usd, cache_write_usd, cache_read_usd):
        if value is not None and value < 0:
            raise ValueError("prices can't be negative")
    row = ModelPriceRow(
        model=model,
        upstream=upstream,
        effective_from=effective_from,
        input_usd_per_mtok=input_usd,
        output_usd_per_mtok=output_usd,
        cache_write_usd_per_mtok=(
            cache_write_usd if cache_write_usd is not None else input_usd * Decimal("1.25")
        ),
        cache_read_usd_per_mtok=(
            cache_read_usd if cache_read_usd is not None else input_usd * Decimal("0.1")
        ),
        note=note,
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="pricing.price_added",
        target_type="model_price",
        target_id=row.id,
        details={
            "model": model,
            "upstream": upstream,
            "effective_from": effective_from.isoformat(),
            "input_usd_per_mtok": str(row.input_usd_per_mtok),
            "output_usd_per_mtok": str(row.output_usd_per_mtok),
        },
    )
    return row


class DbPriceSource:
    """The price table in memory, refreshed in the **background**: ``book`` never waits on
    the database, so pricing a request (on the settle path) can't be slowed by Postgres.

    Until the first load finishes it answers with the built-in defaults; ``refresh`` loads
    now (the gateway awaits one, bounded, at start-up). When the cached book is older than
    ``ttl_seconds``, ``book`` starts one refresh task and keeps answering from the cache. A
    failed load keeps the last good book (or the defaults) and is retried after 5 s.
    """

    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._ttl = ttl_seconds
        self._clock = clock
        self._book: PriceBook | None = None
        self._loaded_at = -float("inf")
        self._task: asyncio.Task[None] | None = None

    async def refresh(self) -> None:
        try:
            async with self._session() as db:
                book = await load_price_book(db)
        except Exception as error:
            log.error("pricing.load_failed", error=type(error).__name__)
            self._loaded_at = self._clock() - self._ttl + 5  # try again in 5 s
            return
        if not book.prices:
            log.error("pricing.table_empty", detail="charging the built-in default prices")
            book = DEFAULT_PRICE_BOOK
        self._book, self._loaded_at = book, self._clock()

    async def book(self) -> PriceBook:
        stale = self._clock() - self._loaded_at >= self._ttl
        if stale and (self._task is None or self._task.done()):
            self._loaded_at = self._clock()  # one refresh at a time
            self._task = asyncio.create_task(self.refresh(), name="price-refresh")
        return self._book or DEFAULT_PRICE_BOOK

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


class StaticPriceSource:
    def __init__(self, book: PriceBook = DEFAULT_PRICE_BOOK) -> None:
        self._book = book

    async def book(self) -> PriceBook:
        return self._book
