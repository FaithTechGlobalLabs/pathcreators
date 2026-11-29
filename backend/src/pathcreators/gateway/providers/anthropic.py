"""The first adapter: the Anthropic API key pool (``anthropic_api``, tier 1, ADR-001).

Byte-for-byte passthrough. Only the model may change (the upstream's ``model_map``); when it
doesn't, the request body is forwarded exactly as Claude Code sent it. Of the query string
only ``beta`` passes (Claude Code sends ``?beta=true``). The pool key comes from the
encrypted credential store and replaces whatever credential the builder sent.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlencode

from pathcreators.domain.upstreams.spec import UpstreamSpec
from pathcreators.gateway.providers.base import (
    PROBE_MESSAGES,
    AdapterContext,
    AdapterUnavailableError,
    UpstreamRequest,
    UpstreamResponse,
    probe_model,
)
from pathcreators.gateway.providers.headers import (
    DEFAULT_ANTHROPIC_VERSION,
    NO_COMPRESSION,
    forward_request_headers,
    forward_response_headers,
)

FORWARD_QUERY_PARAMS = frozenset({"beta"})
"""Query parameters passed to the upstream (Claude Code sends ``?beta=true``). Anything else a
client adds is dropped, so nobody can steer the upstream call through the URL."""


def upstream_url(base_url: str, path: str, query: str) -> str:
    kept = urlencode(
        [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k in FORWARD_QUERY_PARAMS]
    )
    return base_url.rstrip("/") + path + (f"?{kept}" if kept else "")


class AnthropicApiAdapter:
    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec
        self._client = ctx.client
        self._credentials = ctx.credentials

    async def _key(self) -> str:
        if self.spec.credential_id is None:
            raise AdapterUnavailableError(f"upstream {self.spec.name}: no credential configured")
        return await self._credentials.secret_for(self.spec.credential_id)

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        served = self.spec.served_model(request.model)
        content = (
            request.raw
            if served == request.model
            else json.dumps({**request.body, "model": served}, separators=(",", ":")).encode()
        )
        headers = forward_request_headers(request.headers)
        headers["content-type"] = "application/json"
        headers.setdefault("anthropic-version", DEFAULT_ANTHROPIC_VERSION)
        headers.update(NO_COMPRESSION)
        headers["x-api-key"] = await self._key()
        outgoing = self._client.build_request(
            "POST",
            upstream_url(self.spec.base_url, request.path, request.query),
            content=content,
            headers=headers,
        )
        response = await self._client.send(outgoing, stream=True)
        return UpstreamResponse(
            status=response.status_code,
            headers=forward_response_headers(response.headers),
            # Decoded bytes: if an upstream compresses anyway, httpx decodes it here, so the
            # builder never gets bytes whose content-encoding header was dropped.
            body=response.aiter_bytes(),
            close=response.aclose,
            served_model=served,
        )

    async def probe(self) -> int:
        """``count_tokens`` is free and checks reachability and the key in one call."""
        response = await self._client.post(
            self.spec.base_url.rstrip("/") + "/v1/messages/count_tokens",
            json={"model": probe_model(self.spec), "messages": PROBE_MESSAGES},
            headers={
                "x-api-key": await self._key(),
                "anthropic-version": DEFAULT_ANTHROPIC_VERSION,
                **NO_COMPRESSION,
            },
        )
        return response.status_code
