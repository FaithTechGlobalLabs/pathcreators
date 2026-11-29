"""Model prices and cost maths (D-06: the AI quota is measured in cost).

**The cost unit is the micro-dollar** (``usd_micros``, 1/1,000,000 USD), stored as an integer.
It falls straight out of how providers publish prices: a price of *P* US dollars per million
tokens is exactly *P* micro-dollars per token, so::

    cost_micros = input x P_in + output x P_out + cache_write x P_cw + cache_read x P_cr

rounded **up** to a whole micro-dollar per request (a request never costs 0 when it used
tokens, and rounding never lets a team creep past its budget).

A price applies to a model name pattern (``fnmatch``: ``claude-opus-5-5*`` also covers dated
ids) and, optionally, to one upstream (``upstream``: an upstream name pattern, ``*`` for any),
from ``effective_from`` on. For a request the most specific price wins: an exact model over a
pattern, a longer pattern over a shorter one, a named upstream over ``*``; among those, the
latest ``effective_from`` that is not in the future. A model with no price at all is charged
the ``*`` fallback row, which is deliberately the most expensive one we know, so an unpriced
model can only over-count (it is logged as ``pricing.unpriced_model``).

Prices are data (``model_prices`` table, NFR-07): add a row with a new ``effective_from`` to
change one (``python -m pathcreators.domain.pricing set ...``); history stays, and every usage
record says which price it was charged at.
"""

from __future__ import annotations

import fnmatch
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

MICROS_PER_USD = 1_000_000
FALLBACK_MODEL = "*"

# When the seeded prices start applying. Older usage does not exist.
DEFAULT_EFFECTIVE_FROM = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class ModelPrice:
    """US dollars per million tokens (= micro-dollars per token)."""

    model: str
    input: Decimal
    output: Decimal
    cache_write: Decimal
    cache_read: Decimal
    effective_from: datetime = DEFAULT_EFFECTIVE_FROM
    upstream: str = "*"
    ref: str = ""
    """The row id (``model_prices.id``) or a short label, recorded on each usage record."""

    def matches(self, model: str, upstream: str) -> bool:
        return fnmatch.fnmatchcase(model, self.model) and fnmatch.fnmatchcase(
            upstream, self.upstream
        )

    def specificity(self) -> tuple[int, int, int, int]:
        def score(pattern: str) -> tuple[int, int]:
            wild = any(c in pattern for c in "*?[")
            return (0 if wild else 1, len(pattern.replace("*", "")))

        model, upstream = score(self.model), score(self.upstream)
        return (*model, *upstream)


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_creation_input_tokens
            + self.cache_read_input_tokens
        )


def cost_micros(usage: TokenUsage, price: ModelPrice) -> int:
    """What ``usage`` costs at ``price``, in micro-dollars, rounded up."""
    exact = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_creation_input_tokens * price.cache_write
        + usage.cache_read_input_tokens * price.cache_read
    )
    return math.ceil(exact) if exact > 0 else 0


def _d(value: str) -> Decimal:
    return Decimal(value)


def _row(model: str, inp: str, out: str, cache_read: str) -> ModelPrice:
    """A first-party Anthropic API price: 5-minute cache writes cost 1.25x input."""
    return ModelPrice(
        model=model,
        input=_d(inp),
        output=_d(out),
        cache_write=_d(inp) * Decimal("1.25"),
        cache_read=_d(cache_read),
        ref="default",
    )


DEFAULT_PRICES: tuple[ModelPrice, ...] = (
    # Anthropic first-party list prices, USD per million tokens (pricing page, read
    # 2026-11-29). The migration seeds exactly these rows; edit the table, not this list.
    _row("claude-fable-5-2*", "8", "40", "0.20"),
    _row("claude-mythos-5-2*", "8", "40", "0.20"),
    _row("claude-fable-5-1*", "10", "50", "0.25"),
    _row("claude-mythos-5-1*", "10", "50", "0.25"),
    _row("claude-fable-5", "10", "50", "1.00"),
    _row("claude-mythos-5", "10", "50", "1.00"),
    _row("claude-opus-5-5*", "4", "20", "0.20"),
    _row("claude-opus-5", "5", "25", "0.50"),
    _row("claude-opus-4-8*", "5", "25", "0.50"),
    _row("claude-opus-4-7*", "5", "25", "0.50"),
    _row("claude-opus-4-6*", "5", "25", "0.50"),
    _row("claude-sonnet-5-5*", "2", "10", "0.10"),
    _row("claude-sonnet-5", "2", "10", "0.20"),
    _row("claude-sonnet-4-6*", "3", "15", "0.30"),
    _row("claude-sonnet-4-5*", "3", "15", "0.30"),
    # Haiku 5.5: prompts up to 100K tokens (longer prompts cost more; Claude Code rarely
    # sends them to Haiku). Revisit with the pilot's real usage (D-06).
    _row("claude-haiku-5-5*", "0.10", "0.50", "0.01"),
    _row("claude-haiku-4-5*", "1", "5", "0.10"),
    # Anything else (an unpriced or translated model): the most expensive known price.
    _row(FALLBACK_MODEL, "10", "50", "1.00"),
)


class PriceBook:
    """Picks the price for a request. Pure and in memory; built from the table rows."""

    def __init__(self, prices: Iterable[ModelPrice]) -> None:
        self.prices: Sequence[ModelPrice] = tuple(prices)

    def price_for(self, model: str, upstream: str = "", at: datetime | None = None) -> ModelPrice:
        when = at or datetime.now(UTC)
        candidates = [
            p
            for p in self.prices
            if p.effective_from <= when and p.matches(model or "", upstream or "")
        ]
        if not candidates:
            # No fallback row in the table (someone deleted it): the safe built-in one.
            return DEFAULT_PRICES[-1]
        return max(candidates, key=lambda p: (p.specificity(), p.effective_from))

    def is_fallback(self, price: ModelPrice) -> bool:
        return price.model == FALLBACK_MODEL


DEFAULT_PRICE_BOOK = PriceBook(DEFAULT_PRICES)
