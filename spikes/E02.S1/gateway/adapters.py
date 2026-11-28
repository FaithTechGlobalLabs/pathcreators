"""Provider adapters: one interface, many upstream types (C-12, GW-12, GW-15).

Every adapter takes an Anthropic Messages request and returns an
Anthropic-format response (status, headers, async byte stream). The pool
only ever talks to this interface.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from gateway.config import GatewayConfig, MissingSecret, UpstreamConfig
from gateway.sse import SSEParser, sse_event
from gateway.translate import OpenAIStreamTranslator, anthropic_to_openai, openai_error_to_anthropic, openai_to_anthropic

# Request headers forwarded to Anthropic-format upstreams, allowlisted by prefix.
# The gateway docs ask for anthropic-* to pass through verbatim (never allowlisting
# beta values) and Claude Code sends several x-claude-code-* headers (session id,
# request class...). Client credentials (authorization, x-api-key) are never copied.
FORWARD_PREFIXES = ("anthropic-", "x-claude-code-")
FORWARD_EXACT = {"content-type"}
RESPONSE_HEADERS = {"content-type", "request-id", "retry-after", "x-should-retry"}
# Ask upstreams for an uncompressed body. The gateway streams bytes straight to the
# builder and does not forward content-encoding; httpx would otherwise advertise gzip.
NO_COMPRESSION = {"accept-encoding": "identity"}


class AdapterUnavailable(RuntimeError):
    """The adapter cannot serve at all (missing credential, not implemented)."""


class UpstreamStreamError(Exception):
    """The upstream stream was malformed or ended before the response was complete."""


def forward_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower().startswith(FORWARD_PREFIXES) or k.lower() in FORWARD_EXACT}


def _url(base: str, path: str, query: str) -> str:
    return base.rstrip("/") + path + (f"?{query}" if query else "")


def _body_stream(resp: httpx.Response) -> AsyncIterator[bytes]:
    """Decoded body bytes. We ask for identity encoding, but if an upstream compresses
    anyway, httpx decodes it here, so the builder never gets bytes whose
    content-encoding header was dropped."""
    return resp.aiter_bytes()


@dataclass
class UpstreamResponse:
    status: int
    headers: dict[str, str]
    body: AsyncIterator[bytes]
    close: Callable[[], Awaitable[None]]
    served_model: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    async def read_all(self) -> bytes:
        data = b"".join([c async for c in self.body])
        await self.close()
        return data


async def _noop() -> None:
    return None


async def _once(data: bytes) -> AsyncIterator[bytes]:
    yield data


class ProviderAdapter(Protocol):
    upstream: UpstreamConfig

    async def send(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> UpstreamResponse: ...


class AnthropicAdapter:
    """Anthropic Messages API (or anything speaking it: a mock, another proxy)."""

    def __init__(self, upstream: UpstreamConfig, cfg: GatewayConfig, client: httpx.AsyncClient) -> None:
        self.upstream = upstream
        self.cfg = cfg
        self.client = client

    def _key(self) -> str:
        if not self.upstream.credential_ref:
            raise AdapterUnavailable(f"upstream {self.upstream.id}: no credential_ref configured")
        try:
            return self.cfg.read_secret(self.upstream.credential_ref)
        except MissingSecret as e:
            raise AdapterUnavailable(str(e)) from e

    async def send(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> UpstreamResponse:
        out_body = dict(body)
        served = self.upstream.served_model(body.get("model", ""))
        out_body["model"] = served
        fwd = forward_headers(headers)
        fwd["x-api-key"] = self._key()
        fwd.setdefault("anthropic-version", "2023-06-01")
        fwd.update(NO_COMPRESSION)
        # The query string (Claude Code sends ?beta=true) passes through verbatim.
        req = self.client.build_request("POST", _url(self.upstream.base_url, path, query), json=out_body, headers=fwd)
        resp = await self.client.send(req, stream=True)
        return UpstreamResponse(
            status=resp.status_code,
            headers={k: v for k, v in resp.headers.items() if k.lower() in RESPONSE_HEADERS},
            body=_body_stream(resp),
            close=resp.aclose,
            served_model=served,
        )


class VertexAdapter(AnthropicAdapter):
    """Claude on Google Vertex AI: same Messages body, model moves into the URL.

    Credential: a short-lived OAuth access token in the secret file named by
    credential_ref (minted by google-auth in the real service). BLOCKED on a
    GCP project: tested only against a mock.
    """

    async def send(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> UpstreamResponse:
        # Vertex has its own URL scheme; Anthropic API query flags (beta=true) don't apply.
        served = self.upstream.served_model(body.get("model", ""))
        region, project = self.upstream.extra.get("region", "us-east5"), self.upstream.extra.get("project", "")
        if not project:
            raise AdapterUnavailable(f"upstream {self.upstream.id}: vertex project not configured")
        base = f"{self.upstream.base_url.rstrip('/')}/v1/projects/{project}/locations/{region}/publishers/anthropic/models"
        if path.endswith("count_tokens"):
            url = f"{base}/count-tokens:rawPredict"  # body keeps "model" for count-tokens
            out_body = dict(body, model=served)
        else:
            url = f"{base}/{served}:{'streamRawPredict' if body.get('stream') else 'rawPredict'}"
            out_body = {k: v for k, v in body.items() if k != "model"}
        out_body["anthropic_version"] = "vertex-2023-10-16"
        fwd = {"content-type": "application/json", "authorization": f"Bearer {self._key()}", **NO_COMPRESSION}
        if headers.get("anthropic-beta"):
            fwd["anthropic-beta"] = headers["anthropic-beta"]
        resp = await self.client.send(self.client.build_request("POST", url, json=out_body, headers=fwd), stream=True)
        return UpstreamResponse(resp.status_code, {k: v for k, v in resp.headers.items() if k.lower() in RESPONSE_HEADERS}, _body_stream(resp), resp.aclose, served)


class BedrockAdapter:
    """Placeholder: Bedrock needs SigV4 (or a Bedrock API key) and AWS event-stream decoding.

    Not built in the spike (no AWS account). ADR-008 recommends using
    LiteLLM's Bedrock provider as a library, or boto3, behind this interface.
    """

    def __init__(self, upstream: UpstreamConfig, cfg: GatewayConfig, client: httpx.AsyncClient) -> None:
        self.upstream = upstream

    async def send(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> UpstreamResponse:
        raise AdapterUnavailable(f"upstream {self.upstream.id}: Bedrock adapter not implemented in the spike (BLOCKED: no AWS credentials)")


class OpenAITranslationAdapter:
    """Any OpenAI-compatible chat-completions provider, via translation (GW-15)."""

    def __init__(self, upstream: UpstreamConfig, cfg: GatewayConfig, client: httpx.AsyncClient) -> None:
        self.upstream = upstream
        self.cfg = cfg
        self.client = client

    async def send(self, path: str, body: dict[str, Any], headers: dict[str, str], query: str = "") -> UpstreamResponse:
        requested = body.get("model", "")
        served = self.upstream.served_model(requested)
        if path.endswith("count_tokens"):
            est = max(1, len(json.dumps(body)) // 4)
            return UpstreamResponse(200, {"content-type": "application/json"}, _once(json.dumps({"input_tokens": est}).encode()), _noop, served)
        try:
            key = self.cfg.read_secret(self.upstream.credential_ref) if self.upstream.credential_ref else None
        except MissingSecret as e:
            raise AdapterUnavailable(str(e)) from e
        req_body = anthropic_to_openai(body, served, max_tokens_limit=self.upstream.capabilities.max_output_tokens)
        hdrs = {"content-type": "application/json", **NO_COMPRESSION}
        if key:
            hdrs["authorization"] = f"Bearer {key}"
        url = self.upstream.base_url.rstrip("/") + "/chat/completions"
        resp = await self.client.send(self.client.build_request("POST", url, json=req_body, headers=hdrs), stream=True)
        if resp.status_code != 200:
            raw = await resp.aread()
            await resp.aclose()
            err = json.dumps(openai_error_to_anthropic(resp.status_code, raw)).encode()
            return UpstreamResponse(resp.status_code, {"content-type": "application/json"}, _once(err), _noop, served)
        if not body.get("stream"):
            raw = await resp.aread()
            await resp.aclose()
            try:
                translated_body = openai_to_anthropic(json.loads(raw), requested)
            except ValueError:
                err = {"type": "error", "error": {"type": "api_error", "message": "upstream (translated): invalid JSON from the provider"}}
                return UpstreamResponse(502, {"content-type": "application/json"}, _once(json.dumps(err).encode()), _noop, served)  # 502: pool fails over
            return UpstreamResponse(200, {"content-type": "application/json"}, _once(json.dumps(translated_body).encode()), _noop, served)

        async def translated() -> AsyncIterator[bytes]:
            tr = OpenAIStreamTranslator(requested)
            parser = SSEParser()
            done = False
            yield tr.start()
            yield sse_event("ping", {"type": "ping"})
            async for chunk in _body_stream(resp):
                for ev in parser.feed(chunk):
                    if ev.data.strip() == "[DONE]":
                        done = True
                        continue
                    try:
                        chunk_obj = json.loads(ev.data)
                    except ValueError as e:
                        raise UpstreamStreamError("invalid JSON in the provider stream") from e
                    for out in tr.feed(chunk_obj):
                        yield out
            if not (done or tr.finish):
                # The provider closed the stream without [DONE] or a finish_reason:
                # don't invent a message_stop for an incomplete answer.
                raise UpstreamStreamError("provider stream ended before the response was complete")
            for out in tr.end():
                yield out

        return UpstreamResponse(200, {"content-type": "text/event-stream"}, translated(), resp.aclose, served)


ADAPTERS: dict[str, type] = {
    "anthropic": AnthropicAdapter,
    "vertex": VertexAdapter,
    "bedrock": BedrockAdapter,
    "openai_translate": OpenAITranslationAdapter,
}


def build_adapter(upstream: UpstreamConfig, cfg: GatewayConfig, client: httpx.AsyncClient) -> ProviderAdapter:
    try:
        cls = ADAPTERS[upstream.type]
    except KeyError as e:
        raise ValueError(f"unknown upstream type {upstream.type!r}") from e
    return cls(upstream, cfg, client)
