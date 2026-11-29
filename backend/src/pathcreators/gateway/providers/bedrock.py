"""Claude on Amazon Bedrock (``cloud_claude`` with ``settings.provider = bedrock``).

Wire format (Bedrock Runtime, Anthropic Claude Messages API):

* ``POST {base_url}/model/{modelId}/invoke`` (JSON answer) or
  ``.../invoke-with-response-stream`` (``application/vnd.amazon.eventstream``). The model id
  is URL-encoded in the path (``:`` → ``%3A``); SigV4 signs the path encoded once more, as
  botocore does for every non-S3 service.
* Body: the Anthropic Messages body without ``model`` and ``stream``, plus
  ``"anthropic_version": "bedrock-2023-05-31"``; betas travel in the body as
  ``anthropic_beta: [...]`` instead of a header.
* Stream: one event-stream message per Anthropic event, ``:event-type: chunk``, payload
  ``{"bytes": "<base64 of the event JSON>"}``. The last event carries
  ``amazon-bedrock-invocationMetrics``, which is stripped (usage is read from the Anthropic
  events, as for every upstream). A ``:message-type: exception`` frame mid-stream ends the
  stream as truncated (the proxy sends a retryable error and opens the circuit).
* ``count_tokens``: ``POST /model/{modelId}/count-tokens`` with
  ``{"input": {"invokeModel": {"body": "<the invoke body as a string>"}}}`` →
  ``{"inputTokens": n}``. **Confirm at go-live** (newer API, not in every region); when it is
  refused the gateway answers with a local estimate.

**Confirm at go-live:** which betas and which newer body fields (``context_management``…)
Bedrock accepts for the chosen models (``settings.forward_betas``), and the throttling
status codes per region.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import quote

import httpx2 as httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from botocore.eventstream import EventStreamBuffer
from botocore.exceptions import ParamValidationError

from pathcreators.domain.upstreams.spec import UpstreamSpec, valid_model_id
from pathcreators.gateway.providers.base import (
    PROBE_MESSAGES,
    AdapterContext,
    AdapterUnavailableError,
    UpstreamRequest,
    UpstreamResponse,
    UpstreamStreamError,
    once,
    probe_model,
)
from pathcreators.gateway.providers.cloud import betas_for
from pathcreators.gateway.providers.headers import NO_COMPRESSION, forward_response_headers
from pathcreators.gateway.providers.sse import sse_event

BEDROCK_VERSION = "bedrock-2023-05-31"
SIGNING_SERVICE = "bedrock"
METRICS_KEY = "amazon-bedrock-invocationMetrics"
MAX_ERROR_BYTES = 64 * 1024

MODEL_ACCESS = re.compile(r"\bmodel\b", re.IGNORECASE)
# Bedrock error type → (status the pool acts on, Anthropic error type).
ERRORS: dict[str, tuple[int, str]] = {
    "ValidationException": (400, "invalid_request_error"),
    "AccessDeniedException": (403, "authentication_error"),
    "UnrecognizedClientException": (403, "authentication_error"),
    "ExpiredTokenException": (403, "authentication_error"),
    "InvalidSignatureException": (403, "authentication_error"),
    "ResourceNotFoundException": (404, "not_found_error"),
    "ModelTimeoutException": (504, "overloaded_error"),
    "ModelErrorException": (502, "api_error"),
    "ThrottlingException": (429, "rate_limit_error"),
    "ServiceQuotaExceededException": (429, "rate_limit_error"),
    "ModelNotReadyException": (503, "overloaded_error"),
    "InternalServerException": (500, "api_error"),
    "ServiceUnavailableException": (529, "overloaded_error"),
}


@dataclass(frozen=True)
class BedrockCredential:
    access_key_id: str = ""
    secret_access_key: str = ""
    session_token: str | None = None
    api_key: str | None = None

    def __repr__(self) -> str:
        return "BedrockCredential(<redacted>)"

    @classmethod
    def parse(cls, value: str, upstream: str) -> BedrockCredential:
        try:
            raw = json.loads(value)
        except ValueError:
            raw = None
        if not isinstance(raw, dict):
            raise AdapterUnavailableError(
                f"upstream {upstream}: the Bedrock credential must be JSON with access_key_id "
                "and secret_access_key (or api_key)"
            )
        if raw.get("api_key"):
            return cls(api_key=str(raw["api_key"]))
        if not raw.get("access_key_id") or not raw.get("secret_access_key"):
            raise AdapterUnavailableError(
                f"upstream {upstream}: the Bedrock credential lacks access_key_id or "
                "secret_access_key"
            )
        return cls(
            access_key_id=str(raw["access_key_id"]),
            secret_access_key=str(raw["secret_access_key"]),
            session_token=str(raw["session_token"]) if raw.get("session_token") else None,
        )


def bedrock_body(body: Mapping[str, Any], betas: list[str]) -> dict[str, Any]:
    out = {k: v for k, v in body.items() if k not in ("model", "stream")}
    out["anthropic_version"] = BEDROCK_VERSION
    if betas:
        out["anthropic_beta"] = betas
    return out


def bedrock_error(status: int, error_type: str, raw: bytes) -> tuple[int, dict[str, Any]]:
    """Status and Anthropic error body for a Bedrock error answer."""
    kind = error_type.split(":", 1)[0].strip()
    try:
        detail = json.loads(raw).get("message")
    except (ValueError, AttributeError):
        detail = None
    mapped = ERRORS.get(kind)
    if mapped is None:
        mapped = (status, "api_error" if status >= 500 else "invalid_request_error")
    if kind == "AccessDeniedException" and isinstance(detail, str) and MODEL_ACCESS.search(detail):
        # "You don't have access to the model with the specified model ID": this account has
        # not enabled that model. A model-level answer (try the next upstream, keep the key's
        # circuit closed), not a bad key. **Confirm at go-live** the exact wording.
        mapped = (404, "not_found_error")
    message = f"Claude on Bedrock refused the request ({kind or f'HTTP {status}'})"
    if mapped[0] == 400 and isinstance(detail, str) and detail:
        message += f": {detail[:200]}"
    return mapped[0], {"type": "error", "error": {"type": mapped[1], "message": message}}


async def decode_stream(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """AWS event-stream frames → Anthropic SSE events."""
    buffer = EventStreamBuffer()
    saw_stop = False
    async for chunk in chunks:
        buffer.add_data(chunk)
        try:
            messages = list(buffer)
        except Exception as error:  # botocore's frame and checksum errors share no base class
            raise UpstreamStreamError(
                f"invalid event-stream frame: {type(error).__name__}"
            ) from None
        for message in messages:
            # botocore-stubs types ``headers`` as int; it is the parsed header dict.
            headers = cast(dict[str, Any], message.headers)
            if headers.get(":message-type") == "exception":
                raise UpstreamStreamError(
                    f"Bedrock stream exception: {headers.get(':exception-type', 'unknown')}"
                )
            if headers.get(":message-type") != "event" or headers.get(":event-type") != "chunk":
                continue
            try:
                envelope = json.loads(message.payload)
                event = json.loads(base64.b64decode(envelope["bytes"]))
            except (ValueError, KeyError, TypeError):
                raise UpstreamStreamError("invalid chunk in the Bedrock stream") from None
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise UpstreamStreamError("invalid event in the Bedrock stream")
            event.pop(METRICS_KEY, None)
            saw_stop = saw_stop or event["type"] == "message_stop"
            yield sse_event(event["type"], event)
    if not saw_stop:
        raise UpstreamStreamError("Bedrock stream ended before message_stop")


class BedrockAdapter:
    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec
        self._client: httpx.AsyncClient = ctx.client
        self._credentials = ctx.credentials
        self.region = str(spec.settings.get("region", ""))

    async def _credential(self) -> BedrockCredential:
        if self.spec.credential_id is None:
            raise AdapterUnavailableError(f"upstream {self.spec.name}: no credential configured")
        from pathcreators.domain.upstreams.service import cloud_settings_problem

        problem = cloud_settings_problem(self.spec)
        if problem:
            raise AdapterUnavailableError(f"upstream {self.spec.name}: {problem}")
        value = await self._credentials.secret_for(self.spec.credential_id)
        return BedrockCredential.parse(value, self.spec.name)

    def url(self, model_id: str, action: str) -> str:
        if not valid_model_id(model_id):
            raise AdapterUnavailableError(f"upstream {self.spec.name}: invalid model id")
        return f"{self.spec.base_url.rstrip('/')}/model/{quote(model_id, safe='')}/{action}"

    async def signed(self, url: str, content: bytes, accept: str) -> httpx.Request:
        credential = await self._credential()
        headers = {"content-type": "application/json", "accept": accept, **NO_COMPRESSION}
        if credential.api_key:
            headers["authorization"] = f"Bearer {credential.api_key}"
        else:
            aws = AWSRequest(method="POST", url=url, data=content, headers=headers)
            try:
                SigV4Auth(
                    Credentials(
                        credential.access_key_id,
                        credential.secret_access_key,
                        credential.session_token,
                    ),
                    SIGNING_SERVICE,
                    self.region,
                ).add_auth(aws)
            except ParamValidationError as error:
                raise AdapterUnavailableError(f"upstream {self.spec.name}: {error}") from None
            headers = {k.lower(): str(v) for k, v in aws.headers.items()}
        return self._client.build_request("POST", url, content=content, headers=headers)

    async def _error(self, response: httpx.Response, served: str) -> UpstreamResponse:
        raw = b""
        try:
            async for chunk in response.aiter_bytes():
                raw += chunk
                if len(raw) > MAX_ERROR_BYTES:
                    break
        finally:
            await response.aclose()
        status, body = bedrock_error(
            response.status_code, response.headers.get("x-amzn-errortype", ""), raw
        )
        headers = {"content-type": "application/json"}
        if response.headers.get("retry-after"):
            headers["retry-after"] = response.headers["retry-after"]
        return UpstreamResponse(
            status, headers, once(json.dumps(body).encode()), served_model=served
        )

    async def _count_tokens(self, request: UpstreamRequest, served: str) -> UpstreamResponse:
        invoke = {**bedrock_body(request.body, []), "max_tokens": 1}
        payload = {"input": {"invokeModel": {"body": json.dumps(invoke)}}}
        content = json.dumps(payload).encode()
        outgoing = await self.signed(self.url(served, "count-tokens"), content, "application/json")
        response = await self._client.send(outgoing)
        count: int | None = None
        if response.status_code == 200:
            try:
                value = response.json().get("inputTokens")
                count = value if isinstance(value, int) else None
            except ValueError:
                count = None
        elif response.status_code in (401, 403, 429) or response.status_code >= 500:
            return await self._error(response, served)
        if count is None:  # not offered for this model or region: estimate
            count = max(1, len(request.raw) // 4)
        body = json.dumps({"input_tokens": count}).encode()
        return UpstreamResponse(
            200, {"content-type": "application/json"}, once(body), served_model=served
        )

    async def probe(self) -> int:
        model = probe_model(self.spec)
        invoke = {"anthropic_version": BEDROCK_VERSION, "max_tokens": 1, "messages": PROBE_MESSAGES}
        content = json.dumps({"input": {"invokeModel": {"body": json.dumps(invoke)}}}).encode()
        outgoing = await self.signed(self.url(model, "count-tokens"), content, "application/json")
        response = await self._client.send(outgoing)
        return response.status_code

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        served = self.spec.served_model(request.model)
        if request.path.endswith("/count_tokens"):
            return await self._count_tokens(request, served)
        body = bedrock_body(request.body, betas_for(self.spec, request.headers))
        content = json.dumps(body, separators=(",", ":")).encode()
        if request.stream:
            url = self.url(served, "invoke-with-response-stream")
            outgoing = await self.signed(url, content, "application/vnd.amazon.eventstream")
        else:
            outgoing = await self.signed(self.url(served, "invoke"), content, "application/json")
        response = await self._client.send(outgoing, stream=True)
        if response.status_code != 200:
            return await self._error(response, served)
        headers = forward_response_headers(response.headers)
        if "x-amzn-requestid" in response.headers:
            headers["request-id"] = response.headers["x-amzn-requestid"]
        if not request.stream:
            headers["content-type"] = "application/json"
            return UpstreamResponse(
                200, headers, response.aiter_bytes(), close=response.aclose, served_model=served
            )
        headers["content-type"] = "text/event-stream"
        return UpstreamResponse(
            200,
            headers,
            decode_stream(response.aiter_bytes()),
            close=response.aclose,
            served_model=served,
        )
