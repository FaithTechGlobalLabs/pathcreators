"""Usage metering without a database (E06.S3.T1, GW-05, GW-10)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import inspect

from pathcreators.domain.pricing.prices import DEFAULT_PRICE_BOOK, WEB_SEARCH_MICROS, PriceBook
from pathcreators.domain.pricing.service import StaticPriceSource
from pathcreators.gateway.metering.models import AIUsageRecord
from pathcreators.gateway.metering.sink import MeteringSink
from pathcreators.gateway.metering.writer import BufferedUsageWriter, row_of, team_sums
from pathcreators.gateway.providers.sse import sse_event
from pathcreators.gateway.proxy.service import StreamTally
from pathcreators.gateway.proxy.usage import UsageRecord


def test_translated_streams_report_usage_only_in_the_final_message_delta() -> None:
    """A translating adapter (GW-15) learns usage only at the end of the provider stream, so
    its ``message_start`` says 0 and the final ``message_delta`` carries input and output."""
    tally = StreamTally()
    tally.feed(
        sse_event(
            "message_start",
            {
                "type": "message_start",
                "message": {"usage": {"input_tokens": 0, "output_tokens": 0}},
            },
        )
        + sse_event("content_block_delta", {"type": "content_block_delta", "delta": {}})
        + sse_event(
            "message_delta",
            {"type": "message_delta", "usage": {"input_tokens": 812, "output_tokens": 64}},
        )
        + sse_event("message_stop", {"type": "message_stop"})
    )
    assert (tally.input_tokens, tally.output_tokens, tally.complete) == (812, 64, True)


def test_the_final_message_delta_wins_over_message_start() -> None:
    tally = StreamTally()
    tally.feed(
        sse_event(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "usage": {
                        "input_tokens": 50,
                        "output_tokens": 1,
                        "cache_read_input_tokens": 4000,
                    }
                },
            },
        )
    )
    tally.feed(
        sse_event("message_delta", {"type": "message_delta", "usage": {"output_tokens": 300}})
    )
    assert (tally.input_tokens, tally.output_tokens, tally.cache_read_input_tokens) == (
        50,
        300,
        4000,
    )


def test_usage_rows_have_no_content_columns() -> None:
    """GW-10: nothing that could hold a prompt or an answer."""
    columns = {c.key for c in inspect(AIUsageRecord).columns}
    assert columns == {
        "id", "record_id", "occurred_at", "event_id", "team_id", "builder_id", "token_id", "route",
        "requested_model", "served_model", "upstream", "status", "outcome", "stream",
        "complete", "output_estimated", "input_tokens", "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens", "cost_micros", "price_ref", "request_bytes",
        "response_bytes", "duration_ms", "attempts",
    }  # fmt: skip


def record(**kw: Any) -> UsageRecord:
    base: dict[str, Any] = {
        "route": "/v1/messages",
        "started_at": 1_795_000_000.0,
        "team_id": uuid.uuid4(),
        "event_id": uuid.uuid4(),
        "builder_id": uuid.uuid4(),
        "served_model": "claude-opus-5-5",
        "upstream": "anthropic-1",
        "outcome": "ok",
        "input_tokens": 1000,
        "output_tokens": 100,
    }
    base.update(kw)
    return UsageRecord(**base)


class Recorder:
    def __init__(self) -> None:
        self.records: list[UsageRecord] = []

    async def record(self, usage: UsageRecord) -> None:
        self.records.append(usage)


class Boom:
    async def book(self) -> PriceBook:
        raise RuntimeError("price table down")

    async def settle(self, usage: UsageRecord) -> None:
        raise RuntimeError("redis down")


async def test_the_sink_prices_each_request() -> None:
    out = Recorder()
    sink = MeteringSink(prices=StaticPriceSource(DEFAULT_PRICE_BOOK), downstream=out)
    usage = record()
    await sink.record(usage)
    assert usage.cost_micros == 1000 * 4 + 100 * 20
    assert out.records == [usage]


async def test_a_failing_step_never_stops_the_others() -> None:
    out = Recorder()
    sink = MeteringSink(prices=Boom(), downstream=out, settler=Boom())  # type: ignore[arg-type]
    await sink.record(record())
    assert len(out.records) == 1, "the log line is still written"


def test_records_without_a_team_are_not_stored() -> None:
    writer = BufferedUsageWriter(lambda: None)  # type: ignore[arg-type,return-value]
    writer.add(record(team_id=None, event_id=None, outcome="denied:bad_token"))
    assert writer.pending == 0
    writer.add(record())
    assert writer.pending == 1


def test_the_buffer_is_bounded() -> None:
    writer = BufferedUsageWriter(lambda: None, max_buffer=100, batch_size=1000)  # type: ignore[arg-type,return-value]
    for _ in range(150):
        writer.add(record())
    assert writer.pending == 100
    assert writer.dropped == 50


def test_team_sums_count_cost_tokens_and_admitted_requests() -> None:
    team = uuid.uuid4()
    rows = [
        row_of(record(team_id=team, cost_micros=10, input_tokens=5, output_tokens=1)),
        row_of(record(team_id=team, cost_micros=0, input_tokens=0, output_tokens=0,
                      outcome="denied:rate_limited")),
    ]  # fmt: skip
    s = team_sums(rows)[team]
    assert (s.cost, s.tokens, s.requests) == (10, 6, 1)


def test_rows_never_exceed_column_sizes() -> None:
    row = row_of(record(requested_model="m" * 500, attempts=["x" * 500] * 50))
    assert len(row["requested_model"]) == 100
    assert len(row["attempts"]) == 10
    assert len(row["attempts"][0]) == 120


def test_event_capacity_comes_from_the_upstreams_declared_limits() -> None:
    """EVT-02: enabled upstreams' limits add up (per hour); undeclared measures fall back to
    configuration; a pool that declares nothing is the configured estimate."""
    from pathcreators.domain.events.capacity import UpstreamCapacity
    from pathcreators.domain.upstreams import UpstreamSpec, UpstreamType
    from pathcreators.gateway.quota.capacity import pool_capacity

    def spec(name: str, enabled: bool = True, **limits: int) -> UpstreamSpec:
        return UpstreamSpec(
            name=name,
            type=UpstreamType.ANTHROPIC_API,
            base_url="https://api.example.org",
            enabled=enabled,
            limits=limits,
        )

    fallback = UpstreamCapacity(ai_concurrent_builders=99, design_requests_per_hour=3600)
    pool = [
        spec("key-a", requests_per_minute=50, tokens_per_minute=40_000),
        spec("key-b", requests_per_minute=50, tokens_per_minute=40_000),
        spec("key-off", enabled=False, requests_per_minute=1000),
    ]
    capacity = pool_capacity(pool, fallback)
    assert capacity.ai_requests_per_hour == 6_000
    assert capacity.ai_tokens_per_hour == 4_800_000
    assert capacity.ai_concurrent_builders == 99
    assert capacity.design_requests_per_hour == 3600
    assert capacity.source == "upstream pool"
    assert pool_capacity([spec("bare")], fallback) is fallback


class ScriptedWriter(BufferedUsageWriter):
    """The real buffering, batching and supervision; the database write is scripted."""

    def __init__(self, script: list[Exception | None], **kw: Any) -> None:
        super().__init__(lambda: None, **kw)  # type: ignore[arg-type,return-value]
        self.script = script
        self.written: list[Any] = []

    async def _write(self, rows: list[dict[str, Any]]) -> None:
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        self.written += [r["record_id"] for r in rows]


async def _until(check: Any, seconds: float = 3.0) -> None:
    import asyncio

    async with asyncio.timeout(seconds):
        while not check():  # noqa: ASYNC110 - polling a plain attribute in a test
            await asyncio.sleep(0.01)


async def test_the_writer_survives_a_constraint_error_then_a_lost_database() -> None:
    """A batch hits a constraint (so rows go one by one), then the database drops mid-way:
    the unwritten rows go back in the buffer and the writer keeps flushing them."""
    from sqlalchemy.exc import IntegrityError, OperationalError

    writer = ScriptedWriter(
        [IntegrityError("insert", {}, Exception()), OperationalError("insert", {}, Exception())],
        flush_seconds=0.02,
    )
    first, second = record(), record()
    writer.add(first)
    writer.add(second)
    await writer.start()
    try:
        await _until(lambda: len(writer.written) == 2)
        assert writer.written == [first.record_id, second.record_id]
        later = record()
        writer.add(later)
        await _until(lambda: later.record_id in writer.written)
        assert writer.pending == 0
    finally:
        await writer.stop()


async def test_the_writer_loop_restarts_after_an_unexpected_error(
    monkeypatch: Any,
) -> None:
    writer = ScriptedWriter([], flush_seconds=0.01)
    calls = {"n": 0}
    real = writer.flush_once

    async def flaky() -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("a bug in a flush")
        return await real()

    monkeypatch.setattr(writer, "flush_once", flaky)
    monkeypatch.setattr("pathcreators.gateway.metering.writer.MAX_BACKOFF_SECONDS", 0.05)
    writer.add(record())
    await writer.start()
    try:
        await _until(lambda: len(writer.written) == 1)
    finally:
        await writer.stop()


async def test_settling_never_waits_on_the_database() -> None:
    """Postgres hangs: the usage row is buffered, the price comes from memory and the quota
    is settled in Redis with what Redis has; the lease is released and the cost is counted."""
    import asyncio

    from pathcreators.domain.pricing.service import DbPriceSource
    from pathcreators.gateway.quota.service import QuotaSettler, QuotaSource
    from pathcreators.gateway.quota.store import Limits, MemoryQuotaStore, Usage

    class Hanging:
        async def __aenter__(self) -> Any:
            await asyncio.sleep(3600)

        async def __aexit__(self, *exc: object) -> None:
            return None

    class HangingSource(QuotaSource):
        async def quota_for(self, team_id: uuid.UUID) -> Any:
            await asyncio.sleep(3600)

        def peek(self, team_id: uuid.UUID) -> Any:
            return None

    store = MemoryQuotaStore()
    usage = record(cost_micros=0)
    assert usage.team_id is not None
    await store.initialize(usage.team_id, Usage())
    limits = Limits(10**9, 10**9, 10**6, 600, 10, 10)
    admitted = await store.admit(usage.team_id, limits)
    usage.quota_lease = admitted.lease
    prices = DbPriceSource(Hanging, ttl_seconds=0)
    writer = BufferedUsageWriter(Hanging)
    sink = MeteringSink(
        prices=prices,
        downstream=Recorder(),
        settler=QuotaSettler(HangingSource(), store),
        writer=writer,
    )
    async with asyncio.timeout(1):
        await sink.record(usage)
    await prices.close()
    assert usage.cost_micros == 1000 * 4 + 100 * 20  # the built-in prices, from memory
    live = await store.usage(usage.team_id)
    assert live is not None
    assert (live.used_micros, live.in_flight) == (usage.cost_micros, 0)
    assert writer.pending == 1


async def test_an_estimated_output_is_charged_in_full_up_to_max_tokens() -> None:
    """E14.S6 R-21: a script that reads the text and hangs up before the final usage used to
    be charged no more than its reservation (4,096 output tokens at most), so 60k tokens of
    Opus output cost about a tenth of their price. The estimate is now capped only by what the
    model could have produced: the request's ``max_tokens``."""
    sink = MeteringSink(prices=StaticPriceSource(DEFAULT_PRICE_BOOK), downstream=Recorder())
    cut = record(input_tokens=100, output_tokens=60_000, output_estimated=True,
                 quota_reserved_micros=20_000, max_output_tokens=64_000)  # fmt: skip
    await sink.record(cut)
    assert cut.cost_micros == 100 * 4 + 60_000 * 20, "not the 20,000 reserved"
    over = record(input_tokens=100, output_tokens=70_000, output_estimated=True,
                  quota_reserved_micros=20_000, max_output_tokens=64_000)  # fmt: skip
    await sink.record(over)
    assert over.output_tokens == 64_000, "an estimate never exceeds max_tokens"
    assert over.cost_micros == 100 * 4 + 64_000 * 20
    exact = record(output_tokens=50_000, quota_reserved_micros=1_000, max_output_tokens=10)
    await sink.record(exact)
    assert exact.cost_micros == 1000 * 4 + 50_000 * 20, "real usage is never capped"


async def test_web_searches_are_charged_on_top_of_tokens() -> None:
    """E14.S6 F-11: Claude Code's WebSearch is a server tool, billed per search."""
    sink = MeteringSink(prices=StaticPriceSource(DEFAULT_PRICE_BOOK), downstream=Recorder())
    searched = record(web_search_requests=3)
    await sink.record(searched)
    assert searched.cost_micros == 1000 * 4 + 100 * 20 + 3 * WEB_SEARCH_MICROS
    assert WEB_SEARCH_MICROS == 10_000, "$10 per 1,000 searches"


async def test_an_abandoned_request_is_charged_its_reservation() -> None:
    """F-11: Esc before the first byte reached the builder used to cost $0, though the
    upstream had read the whole prompt."""
    sink = MeteringSink(prices=StaticPriceSource(DEFAULT_PRICE_BOOK), downstream=Recorder())
    gone = record(input_tokens=0, output_tokens=0, abandoned=True, quota_reserved_micros=7_500,
                  outcome="client_disconnected")  # fmt: skip
    await sink.record(gone)
    assert (gone.cost_micros, gone.price_ref) == (7_500, "reservation")
    measured = record(abandoned=True, quota_reserved_micros=7_500)
    await sink.record(measured)
    assert measured.cost_micros == 1000 * 4 + 100 * 20, "known usage wins over the reservation"
    refused = record(input_tokens=0, output_tokens=0, quota_reserved_micros=7_500)
    await sink.record(refused)
    assert refused.cost_micros == 0, "only an abandoned request is charged without usage"


def test_count_tokens_and_unserved_requests_do_not_count_as_requests() -> None:
    team = uuid.uuid4()
    rows = [
        row_of(record(team_id=team, route="/v1/messages/count_tokens")),
        row_of(record(team_id=team, outcome="capacity_busy")),
        row_of(record(team_id=team, outcome="refused:too_large")),
        row_of(record(team_id=team, outcome="truncated")),
    ]
    assert team_sums(rows)[team].requests == 1


def test_usage_records_are_in_the_personal_data_registry() -> None:
    from pathcreators.privacy import load_personal_data
    from pathcreators.privacy.registry import policies, sources

    load_personal_data()
    assert "usage.records" in {p.name for p in policies.all()}
    usage = {s.name: s for s in sources.all()}["usage"]
    assert usage.export is not None
    assert usage.erase is None, "builder_id is ON DELETE SET NULL: nothing to erase by hand"
