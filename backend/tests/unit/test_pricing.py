"""Model prices and cost maths (E06.S3.T1, D-06)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pathcreators.domain.pricing.prices import (
    DEFAULT_PRICE_BOOK,
    DEFAULT_PRICES,
    FALLBACK_MODEL,
    ModelPrice,
    PriceBook,
    TokenUsage,
    cost_micros,
)

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


def price(model: str, inp: str, out: str = "0", **kw: object) -> ModelPrice:
    return ModelPrice(
        model=model,
        input=Decimal(inp),
        output=Decimal(out),
        cache_write=Decimal(inp) * Decimal("1.25"),
        cache_read=Decimal(inp) / 10,
        **kw,  # type: ignore[arg-type]
    )


def test_a_dollar_per_million_tokens_is_a_micro_dollar_per_token() -> None:
    p = price("m", "3", "15")
    usage = TokenUsage(
        input_tokens=1000,
        output_tokens=200,
        cache_creation_input_tokens=100,
        cache_read_input_tokens=1000,
    )
    # 1000*3 + 200*15 + 100*3.75 + 1000*0.3 = 3000 + 3000 + 375 + 300
    assert cost_micros(usage, p) == 6675


def test_cost_rounds_up_so_tiny_requests_are_never_free() -> None:
    p = price("claude-haiku-5-5", "0.10", "0.50")
    assert cost_micros(TokenUsage(input_tokens=1), p) == 1
    assert cost_micros(TokenUsage(), p) == 0


def test_dated_model_ids_match_their_family() -> None:
    p = DEFAULT_PRICE_BOOK.price_for("claude-opus-5-5-20261101", at=NOW)
    assert p.model == "claude-opus-5-5*"
    assert p.input == Decimal("4")


def test_an_exact_name_beats_a_pattern_and_opus_5_is_not_opus_5_5() -> None:
    assert DEFAULT_PRICE_BOOK.price_for("claude-opus-5", at=NOW).input == Decimal("5")
    assert DEFAULT_PRICE_BOOK.price_for("claude-opus-5-5", at=NOW).input == Decimal("4")
    assert DEFAULT_PRICE_BOOK.price_for("claude-sonnet-5", at=NOW).cache_read == Decimal("0.20")
    assert DEFAULT_PRICE_BOOK.price_for("claude-sonnet-5-5", at=NOW).cache_read == Decimal("0.10")


def test_an_unknown_model_is_charged_the_expensive_fallback() -> None:
    p = DEFAULT_PRICE_BOOK.price_for("gpt-something", at=NOW)
    assert p.model == FALLBACK_MODEL
    assert DEFAULT_PRICE_BOOK.is_fallback(p)
    top = max(DEFAULT_PRICES, key=lambda x: x.output)
    assert p.output == top.output, "the fallback must never under-charge"


def test_a_new_price_applies_from_its_effective_date_only() -> None:
    old = price("claude-x*", "3", effective_from=NOW - timedelta(days=30))
    new = price("claude-x*", "2", effective_from=NOW + timedelta(days=1))
    book = PriceBook([old, new, price("*", "10")])
    assert book.price_for("claude-x-1", at=NOW).input == Decimal("3")
    assert book.price_for("claude-x-1", at=NOW + timedelta(days=2)).input == Decimal("2")


def test_an_upstream_specific_price_wins_for_that_upstream() -> None:
    anywhere = price("claude-x*", "3")
    vertex = price("claude-x*", "3.3", upstream="vertex-*")
    book = PriceBook([anywhere, vertex])
    assert book.price_for("claude-x-1", "vertex-eu").input == Decimal("3.3")
    assert book.price_for("claude-x-1", "anthropic-1").input == Decimal("3")


def test_an_empty_book_still_charges_safely() -> None:
    assert PriceBook([]).price_for("claude-opus-5-5").model == FALLBACK_MODEL


def test_default_cache_writes_are_one_and_a_quarter_times_input() -> None:
    for p in DEFAULT_PRICES:
        assert p.cache_write == p.input * Decimal("1.25"), p.model
        assert p.cache_read <= p.input
