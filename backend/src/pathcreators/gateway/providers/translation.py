"""Scaffolding for upstreams that don't speak the Anthropic Messages API (GW-15, ADR-008).

E06.S7 builds the translating adapters on this. The E02.S1 spike proved the translator
(``spikes/E02.S1/gateway/translate.py``: Messages ⇄ OpenAI Chat Completions, streaming,
tool use, truncation detection) against a mock provider and the real Claude Code CLI; promote
it into a ``MessagesTranslator`` here and register a ``TranslatingAdapter`` subclass for
``other_provider``. Rules the spike established, which the pool and proxy already honour:

* a translated stream that ends without the provider's end marker, or carries invalid JSON,
  raises ``UpstreamStreamError`` (the proxy ends the stream with an ``error`` event and
  opens the circuit; it never invents a ``message_stop``);
* ``max_tokens`` is clamped to the upstream's ``capabilities.max_output_tokens``;
* upstreams without tool use are skipped for requests with tools (pool capability gate).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from typing import Any, Protocol

import httpx2 as httpx

from pathcreators.domain.upstreams.spec import UpstreamSpec
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    UpstreamRequest,
    UpstreamResponse,
)


class MessagesTranslator(Protocol):
    """Anthropic Messages ⇄ a provider's API."""

    def request(self, body: Mapping[str, Any], served_model: str) -> dict[str, Any]:
        """The provider's request body for an Anthropic Messages body."""
        ...

    def response(self, provider_body: Mapping[str, Any], requested_model: str) -> dict[str, Any]:
        """An Anthropic Messages response for a non-streaming provider response."""
        ...

    def stream(
        self, provider_stream: AsyncIterator[bytes], requested_model: str
    ) -> AsyncIterator[bytes]:
        """Anthropic SSE bytes for a provider stream. Raises ``UpstreamStreamError`` if the
        provider stream is malformed or incomplete."""
        ...


class TranslatingAdapter:
    """Base for translated upstreams. Subclasses set ``translator`` and ``endpoint_path``."""

    translator: MessagesTranslator | None = None
    endpoint_path = "/chat/completions"

    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec
        self._client: httpx.AsyncClient = ctx.client
        self._ctx = ctx

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        raise AdapterUnavailableError(
            f"upstream {self.spec.name}: translation for {self.spec.type.value} is not built "
            "yet (E06.S7)"
        )
