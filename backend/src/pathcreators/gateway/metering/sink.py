"""The gateway's usage sink: price → settle the quota → buffer for the database → log line.

The proxy calls ``record`` once per request on every path (refused, buffered, streamed,
truncated, cancelled), shielded and time-bounded (``proxy/service.py``). Token counts come
from the response: the buffered body's ``usage``, or for streams the tap's reading of
``message_start`` and the final ``message_delta`` (the last usage the API sends, which is
cumulative). Translated providers emit the same Anthropic events (``providers/translation.py``),
so they are metered the same way.

Each step is guarded: a pricing, quota or buffering failure is logged and the next step
still runs, so the request is never held up and the log line is always written. A stream cut
before its final usage (Esc, a dropped upstream) is charged on an estimate of its output
(``UsageRecord.output_estimated``), capped by the request's own ``max_tokens``: never by what
it reserved, which assumes a few thousand output tokens, or reading the text and hanging up
before the final usage would buy output at a fraction of its price (E14.S6 R-21).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

import structlog

from pathcreators.domain.pricing.prices import (
    PriceBook,
    TokenUsage,
    cost_micros,
    server_tool_micros,
)
from pathcreators.gateway.metering.writer import BufferedUsageWriter
from pathcreators.gateway.proxy.usage import UsageRecord, UsageSink
from pathcreators.gateway.quota.service import QuotaSettler

log = structlog.get_logger(__name__)


class PriceSource(Protocol):
    async def book(self) -> PriceBook: ...


def token_usage(usage: UsageRecord) -> TokenUsage:
    return TokenUsage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
    )


class MeteringSink:
    def __init__(
        self,
        *,
        prices: PriceSource,
        downstream: UsageSink,
        settler: QuotaSettler | None = None,
        writer: BufferedUsageWriter | None = None,
    ) -> None:
        self.prices = prices
        self.downstream = downstream
        self.settler = settler
        self.writer = writer

    async def record(self, usage: UsageRecord) -> None:
        # Order matters (fault paths): price from memory, buffer the row (memory), then settle
        # in Redis. Nothing here waits on Postgres: prices are refreshed in the background
        # and the settler reads the team's row only if Redis has no counters at all.
        try:
            await self._price(usage)
        except Exception as error:
            log.error("metering.price_failed", error=type(error).__name__)
        if self.writer is not None:
            try:
                self.writer.add(usage)
            except Exception as error:
                log.error("metering.buffer_failed", error=type(error).__name__)
        if self.settler is not None:
            try:
                await self.settler.settle(usage)
            except Exception as error:
                log.error("metering.settle_failed", error=type(error).__name__)
        await self.downstream.record(usage)

    async def _price(self, usage: UsageRecord) -> None:
        tokens = token_usage(usage)
        if tokens.total == 0 and usage.web_search_requests == 0:
            if usage.abandoned and usage.quota_reserved_micros > 0:
                # Gone before any usage arrived: the upstream still read the prompt and may
                # have started answering. Charge the reservation, not $0 (F-11).
                usage.cost_micros = usage.quota_reserved_micros
                usage.price_ref = "reservation"
            return
        book = await self.prices.book()
        # The model actually served, by its canonical id (``price_for``). Without one (it was
        # never recorded), nothing trustworthy says what ran: the dearest price applies.
        when = datetime.fromtimestamp(usage.started_at, UTC)
        model = usage.served_model
        price = book.price_for(model, usage.upstream, when) if model else book.most_expensive(when)
        if usage.output_estimated and usage.max_output_tokens > 0:
            # A cut stream's output is an estimate (about 4 characters a token): charge it,
            # but never more than the model could have produced.
            usage.output_tokens = min(usage.output_tokens, usage.max_output_tokens)
            tokens = replace(tokens, output_tokens=usage.output_tokens)
        usage.cost_micros = cost_micros(tokens, price) + server_tool_micros(
            usage.web_search_requests
        )
        usage.price_ref = price.ref or "default"
        if book.is_fallback(price):
            log.warning("pricing.unpriced_model", model=model, upstream=usage.upstream)
