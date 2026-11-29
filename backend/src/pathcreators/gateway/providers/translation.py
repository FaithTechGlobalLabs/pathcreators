"""Other LLM providers through translation (``other_provider``, GW-15, ADR-008).

``OpenAICompatAdapter`` serves an Anthropic Messages request from any OpenAI-compatible Chat
Completions API (``settings.provider = openai``; ``base_url`` ends before
``/chat/completions``, e.g. ``https://api.provider.example/v1``). The translation itself is in
``translate.py``. What the pool and proxy rely on:

* the answer is Anthropic-format bytes (SSE or JSON), so the proxy's stream tap, metering and
  quotas work unchanged; usage maps to the same fields (cached prompt tokens included);
* provider errors keep their HTTP status (so 429 and 5xx fail over and 401 marks the key bad)
  with an Anthropic error body;
* a malformed or truncated provider stream raises ``UpstreamStreamError``: the proxy ends the
  stream with a retryable error event and opens the circuit; it never invents a
  ``message_stop``. A non-streaming answer that can't be translated becomes a 502 (fails over);
* ``max_tokens`` is clamped to ``capabilities.max_output_tokens``;
* ``count_tokens`` is estimated locally (about 4 bytes per token): providers have no
  equivalent, and Claude Code only uses it for its context meter.

Whether an other provider may serve an event at all is the routing policy's call
(``policy.py``): allowed type, passing capability test, capability level ``claude_code``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable

import httpx2 as httpx

from pathcreators.domain.upstreams.spec import UpstreamSpec
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    UpstreamRequest,
    UpstreamResponse,
    UpstreamStreamError,
    estimate_tokens,
    once,
)
from pathcreators.gateway.providers.headers import NO_COMPRESSION
from pathcreators.gateway.providers.sse import SSEParser, sse_event
from pathcreators.gateway.providers.translate import (
    ChatStreamTranslator,
    chat_error_to_anthropic,
    from_chat,
    to_chat,
)

JSON = {"content-type": "application/json"}
MAX_ERROR_BYTES = 64 * 1024


def _json(status: int, body: object) -> UpstreamResponse:
    return UpstreamResponse(status, dict(JSON), once(json.dumps(body).encode()))


class OpenAICompatAdapter:
    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec
        self._client: httpx.AsyncClient = ctx.client
        self._credentials = ctx.credentials

    def _url(self, path: str) -> str:
        return self.spec.base_url.rstrip("/") + path

    async def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json", **NO_COMPRESSION}
        if self.spec.credential_id is not None:
            key = await self._credentials.secret_for(self.spec.credential_id)
            headers["authorization"] = f"Bearer {key}"
        elif self.spec.settings.get("auth") != "none":
            raise AdapterUnavailableError(f"upstream {self.spec.name}: no credential configured")
        return headers

    async def probe(self) -> int:
        response = await self._client.get(self._url("/models"), headers=await self._headers())
        return response.status_code

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        served = self.spec.served_model(request.model)
        if request.path.endswith("/count_tokens"):
            estimate = {"input_tokens": max(1, len(request.raw) // 4)}
            response = _json(200, estimate)
            response.served_model = served
            return response
        body = to_chat(request.body, served, self.spec.capabilities.max_output_tokens)
        outgoing = self._client.build_request(
            "POST", self._url("/chat/completions"), json=body, headers=await self._headers()
        )
        upstream = await self._client.send(outgoing, stream=True)
        if upstream.status_code != 200:
            raw = b""
            try:
                async for chunk in upstream.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_ERROR_BYTES:
                        break
            finally:
                await upstream.aclose()
            response = _json(
                upstream.status_code, chat_error_to_anthropic(upstream.status_code, raw)
            )
            retry_after = upstream.headers.get("retry-after")
            if retry_after:
                response.headers["retry-after"] = retry_after
            response.served_model = served
            return response
        if not request.stream:
            try:
                raw = await upstream.aread()
            finally:
                await upstream.aclose()
            try:
                message = from_chat(json.loads(raw), request.model, estimate_tokens(request))
            except (ValueError, UpstreamStreamError, AttributeError):
                failure = {
                    "type": "error",
                    "error": {
                        "type": "api_error",
                        "message": "The AI provider sent an answer that could not be read.",
                    },
                }
                response = _json(502, failure)  # 502: the pool fails over
            else:
                guessed = bool(message.pop("_usage_estimated", False))
                response = _json(200, message)
                response.usage_estimated = guessed
            response.served_model = served
            return response
        response = UpstreamResponse(
            200,
            {"content-type": "text/event-stream"},
            once(b""),
            close=upstream.aclose,
            served_model=served,
        )

        def estimated() -> None:
            response.usage_estimated = True

        response.body = translate_stream(
            upstream.aiter_bytes(), request.model, estimate_tokens(request), estimated
        )
        return response


async def translate_stream(
    chunks: AsyncIterator[bytes],
    requested_model: str,
    input_estimate: int = 0,
    on_estimated: Callable[[], None] | None = None,
) -> AsyncIterator[bytes]:
    """Anthropic SSE for a Chat Completions SSE stream. Nothing is emitted before the provider's
    first event, so a provider that accepts and then dies still fails over invisibly (the
    proxy peeks the first chunk)."""
    translator = ChatStreamTranslator(requested_model, input_estimate)
    parser = SSEParser()
    done = False
    started = False
    async for chunk in chunks:
        for event in parser.feed(chunk):
            if not started:
                started = True
                yield translator.start() + sse_event("ping", {"type": "ping"})
            data = event.data.strip()
            if not data:
                continue
            if data == "[DONE]":
                done = True
                continue
            try:
                parsed = json.loads(data)
            except ValueError:
                raise UpstreamStreamError("invalid JSON in the provider stream") from None
            if not isinstance(parsed, dict):
                raise UpstreamStreamError("unexpected data in the provider stream")
            for out in translator.feed(parsed):
                yield out
    if not (done or translator.finish):
        # Closed without [DONE] or a finish_reason: don't invent a message_stop.
        raise UpstreamStreamError("provider stream ended before the response was complete")
    if not started:
        yield translator.start()
    ended = translator.end()
    if translator.usage_estimated and on_estimated is not None:
        on_estimated()
    for out in ended:
        yield out
