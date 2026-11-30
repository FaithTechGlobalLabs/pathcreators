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

Cloud and translated upstreams (E06.S7) serve models under their own ids. ``canonical_model``
turns a cloud id back into Anthropic's (``us.anthropic.claude-sonnet-4-5-20250929-v1:0`` on
Bedrock and ``claude-sonnet-4-5@20250929`` on Vertex both become
``claude-sonnet-4-5-20250929``). Prices are looked up **only** by that canonical id of the
model actually served (never the requested name, never a raw string), so price rows use
Anthropic's ids; a row for one upstream (``--upstream bedrock-1``, e.g. a regional surcharge)
is more specific and wins. A model id that isn't well formed, or a request with no served
model on record, pays ``most_expensive``. A translated provider's own models (``llama-…``)
have no Claude price: they are charged the ``*`` fallback until an admin adds a row for them.

Prices are data (``model_prices`` table, NFR-07): add a row with a new ``effective_from`` to
change one (``python -m pathcreators.domain.pricing set ...``); history stays, and every usage
record says which price it was charged at.
"""

from __future__ import annotations

import fnmatch
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

MICROS_PER_USD = 1_000_000
_VALID_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@\-\[\]]{0,127}$")
"""Same rule as ``domain.upstreams.spec.valid_model_id`` (kept here: pricing has no imports)."""
_CLOUD_REGION_PREFIX = re.compile(r"^(?:us|eu|apac|au|jp|ca|us-gov|global)\.")
_BEDROCK_VERSION_SUFFIX = re.compile(r"-v\d+(?::\d+)?$")


def canonical_model(model: str) -> str:
    """Anthropic's id for a cloud model id (unchanged when it isn't one)."""
    name = _CLOUD_REGION_PREFIX.sub("", model)
    if name.startswith("anthropic."):
        name = _BEDROCK_VERSION_SUFFIX.sub("", name.removeprefix("anthropic."))
    return name.replace("@", "-")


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
        """``model`` is the canonical id (``canonical_model``) of the model actually served."""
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


WEB_SEARCH_MICROS = 10_000
"""Anthropic's web search fee: $10 per 1,000 searches, the same on every model (pricing page,
read 2026-11-30; re-check under G-27). Charged per ``usage.server_tool_use.web_search_requests``
on top of the tokens (E14.S6 F-11): Claude Code's WebSearch is a server tool, so without this
ordinary use cost the team nothing."""


def server_tool_micros(web_search_requests: int) -> int:
    """What server-side tools cost beyond their tokens, in micro-dollars."""
    return max(web_search_requests, 0) * WEB_SEARCH_MICROS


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

    def most_expensive(self, at: datetime | None = None) -> ModelPrice:
        """The dearest price in force (by output, then input): what an unknown or malformed
        model is charged, so it can only over-count."""
        when = at or datetime.now(UTC)
        live = [p for p in self.prices if p.effective_from <= when]
        return max([*live, DEFAULT_PRICES[-1]], key=lambda p: (p.output, p.input))

    def price_for(self, model: str, upstream: str = "", at: datetime | None = None) -> ModelPrice:
        """The price of the model **served**, looked up by its canonical id. A model id that
        isn't well formed is never matched against patterns: it pays ``most_expensive``."""
        if not _VALID_ID.fullmatch(model or "") or ".." in model:
            return self.most_expensive(at)
        when = at or datetime.now(UTC)
        canonical = canonical_model(model)
        candidates = [
            p
            for p in self.prices
            if p.effective_from <= when and p.matches(canonical, upstream or "")
        ]
        if not candidates:
            # No fallback row in the table (someone deleted it): the safe built-in one.
            return DEFAULT_PRICES[-1]
        return max(candidates, key=lambda p: (p.specificity(), p.effective_from))

    def is_fallback(self, price: ModelPrice) -> bool:
        return price.model == FALLBACK_MODEL


DEFAULT_PRICE_BOOK = PriceBook(DEFAULT_PRICES)
