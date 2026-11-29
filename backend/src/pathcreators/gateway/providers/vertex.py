"""Claude on Google Vertex AI (``cloud_claude`` with ``settings.provider = vertex``).

Wire format (Vertex AI, Anthropic publisher models):

* ``POST {base_url}/v1/projects/{project}/locations/{region}/publishers/anthropic/models/
  {model}:rawPredict`` (JSON) or ``…:streamRawPredict`` (the Anthropic SSE stream, passed
  through byte for byte).
* Body: the Anthropic Messages body without ``model`` (it is in the URL), plus
  ``"anthropic_version": "vertex-2023-10-16"``; ``stream`` stays in the body. Betas travel in
  the ``anthropic-beta`` header.
* ``count_tokens``: ``…/publishers/anthropic/models/count-tokens:rawPredict``, body *with*
  ``model``. **Confirm at go-live** for the chosen region.
* Auth: ``Authorization: Bearer <access token>``. The credential is a service-account JSON key;
  google-auth signs a JWT and trades it for an access token at the key's ``token_uri``, and
  refreshes it before it expires (in a worker thread, so the event loop never blocks; the
  token call itself goes through the gateway's HTTP client). Tokens are cached per process,
  per credential and version. Any other credential type (``authorized_user``, a bare token)
  is refused.

Google's own error bodies (``{"error": {"code", "status", "message"}}``) are mapped to
Anthropic errors; errors the model itself returns are already Anthropic-shaped and pass.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from typing import Any
from urllib.parse import quote

import anyio
import httpx2 as httpx
from google.auth import transport as google_transport
from google.auth.exceptions import GoogleAuthError, TransportError
from google.oauth2 import service_account

from pathcreators.domain.upstreams.spec import UpstreamSpec, valid_model_id
from pathcreators.gateway.providers.base import (
    PROBE_MESSAGES,
    AdapterContext,
    AdapterUnavailableError,
    UpstreamRequest,
    UpstreamResponse,
    once,
    probe_model,
)
from pathcreators.gateway.providers.cloud import betas_for
from pathcreators.gateway.providers.headers import NO_COMPRESSION, forward_response_headers

VERTEX_VERSION = "vertex-2023-10-16"
SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)
MAX_ERROR_BYTES = 64 * 1024

GOOGLE_ERRORS: dict[str, tuple[int, str]] = {
    "INVALID_ARGUMENT": (400, "invalid_request_error"),
    "FAILED_PRECONDITION": (400, "invalid_request_error"),
    "UNAUTHENTICATED": (401, "authentication_error"),
    "PERMISSION_DENIED": (403, "authentication_error"),
    "NOT_FOUND": (404, "not_found_error"),
    "RESOURCE_EXHAUSTED": (429, "rate_limit_error"),
    "UNAVAILABLE": (503, "overloaded_error"),
    "INTERNAL": (500, "api_error"),
    "DEADLINE_EXCEEDED": (504, "overloaded_error"),
}


def vertex_error(status: int, raw: bytes) -> tuple[int, bytes]:
    """Status and Anthropic error body for a Vertex error answer."""
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and parsed.get("type") == "error":
        return status, raw  # the model's own Anthropic error
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        parsed = parsed[0]  # Google sometimes wraps the error in a list
    error = parsed.get("error") if isinstance(parsed, dict) else None
    code = str(error.get("status", "")) if isinstance(error, dict) else ""
    mapped = GOOGLE_ERRORS.get(code)
    if mapped is None:
        mapped = (status, "api_error" if status >= 500 else "invalid_request_error")
    message = f"Claude on Vertex AI refused the request ({code or f'HTTP {status}'})"
    if mapped[0] == 400 and isinstance(error, dict) and isinstance(error.get("message"), str):
        message += f": {error['message'][:200]}"
    body = {"type": "error", "error": {"type": mapped[1], "message": message}}
    return mapped[0], json.dumps(body).encode()


class _Answer(google_transport.Response):
    def __init__(self, status: int, headers: dict[str, str], data: bytes) -> None:
        self._status, self._headers, self._data = status, headers, data

    @property
    def status(self) -> int:
        return self._status

    @property
    def headers(self) -> dict[str, str]:
        return self._headers

    @property
    def data(self) -> bytes:
        return self._data


class GatewayHttp(google_transport.Request):
    """google-auth's HTTP calls (the token exchange), made with the gateway's own async client
    from the worker thread google-auth runs in: same timeouts and proxy rules as every
    upstream call, and no second HTTP stack."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> google_transport.Response:
        async def call() -> _Answer:
            try:
                answer = await self._client.request(
                    method, url, content=body, headers=headers, timeout=timeout or 30.0
                )
            except httpx.HTTPError as error:
                raise TransportError(type(error).__name__) from None  # type: ignore[no-untyped-call]
            return _Answer(answer.status_code, dict(answer.headers), answer.content)

        return anyio.from_thread.run(call)


class VertexTokens:
    """Access tokens for one credential value (one credential id and version), refreshed
    before they expire. Only service-account keys are accepted: an ``authorized_user`` or any
    other credential type is refused, so a person's own Google login can never be used."""

    def __init__(self, label: str, value: str) -> None:
        self._label = label
        self._lock = asyncio.Lock()
        try:
            info: Any = json.loads(value)
        except ValueError:
            info = None
        if not isinstance(info, dict) or info.get("type") != "service_account":
            raise AdapterUnavailableError(
                f"upstream {label}: the Vertex credential must be a service-account JSON key"
            )
        try:
            self._creds = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
                info, scopes=list(SCOPES)
            )
        except (ValueError, KeyError) as error:
            raise AdapterUnavailableError(
                f"upstream {label}: the service-account key is unreadable ({type(error).__name__})"
            ) from None

    def __repr__(self) -> str:
        return f"VertexTokens({self._label})"

    async def token(self, client: httpx.AsyncClient) -> str:
        async with self._lock:
            if not self._creds.valid:
                try:
                    await anyio.to_thread.run_sync(self._creds.refresh, GatewayHttp(client))
                except GoogleAuthError as error:
                    raise AdapterUnavailableError(
                        f"upstream {self._label}: Google refused the service-account key "
                        f"({type(error).__name__})"
                    ) from None
            return str(self._creds.token)


_TOKENS: dict[uuid.UUID, tuple[str, VertexTokens]] = {}
"""Process-wide: one token per credential, kept across pool rebuilds (every routing change
rebuilds the adapters), replaced when the credential's value changes (a rotation)."""


def tokens_for(credential_id: uuid.UUID, value: str, label: str) -> VertexTokens:
    version = hashlib.sha256(value.encode()).hexdigest()
    found = _TOKENS.get(credential_id)
    if found is not None and found[0] == version:
        return found[1]
    tokens = VertexTokens(label, value)
    _TOKENS[credential_id] = (version, tokens)
    return tokens


class VertexAdapter:
    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec
        self._client: httpx.AsyncClient = ctx.client
        self._credentials = ctx.credentials
        self.project = str(spec.settings.get("project", ""))
        self.region = str(spec.settings.get("region", ""))

    def _problem(self) -> str | None:
        from pathcreators.domain.upstreams.service import cloud_settings_problem

        return cloud_settings_problem(self.spec)

    def _models_url(self) -> str:
        return (
            f"{self.spec.base_url.rstrip('/')}/v1/projects/{self.project}/locations/"
            f"{self.region}/publishers/anthropic/models"
        )

    async def _headers(self, request: UpstreamRequest | None = None) -> dict[str, str]:
        if self.spec.credential_id is None:
            raise AdapterUnavailableError(f"upstream {self.spec.name}: no credential configured")
        problem = self._problem()
        if problem:
            raise AdapterUnavailableError(f"upstream {self.spec.name}: {problem}")
        value = await self._credentials.secret_for(self.spec.credential_id)
        tokens = tokens_for(self.spec.credential_id, value, self.spec.name)
        headers = {
            "content-type": "application/json",
            "authorization": f"Bearer {await tokens.token(self._client)}",
            **NO_COMPRESSION,
        }
        if request is not None:
            betas = betas_for(self.spec, request.headers)
            if betas:
                headers["anthropic-beta"] = ",".join(betas)
        return headers

    async def probe(self) -> int:
        body = {
            "model": probe_model(self.spec),
            "anthropic_version": VERTEX_VERSION,
            "messages": PROBE_MESSAGES,
        }
        response = await self._client.post(
            f"{self._models_url()}/count-tokens:rawPredict",
            json=body,
            headers=await self._headers(),
        )
        return response.status_code

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        served = self.spec.served_model(request.model)
        if request.path.endswith("/count_tokens"):
            url = f"{self._models_url()}/count-tokens:rawPredict"
            body: dict[str, Any] = {**request.body, "model": served}
        else:
            action = "streamRawPredict" if request.stream else "rawPredict"
            if not valid_model_id(served):
                raise AdapterUnavailableError(f"upstream {self.spec.name}: invalid model id")
            url = f"{self._models_url()}/{quote(served, safe='@')}:{action}"
            body = {k: v for k, v in request.body.items() if k != "model"}
        body["anthropic_version"] = VERTEX_VERSION
        outgoing = self._client.build_request(
            "POST",
            url,
            content=json.dumps(body, separators=(",", ":")).encode(),
            headers=await self._headers(request),
        )
        response = await self._client.send(outgoing, stream=True)
        if response.status_code != 200:
            raw = b""
            try:
                async for chunk in response.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_ERROR_BYTES:
                        break
            finally:
                await response.aclose()
            status, mapped = vertex_error(response.status_code, raw)
            headers = {"content-type": "application/json"}
            if response.headers.get("retry-after"):
                headers["retry-after"] = response.headers["retry-after"]
            return UpstreamResponse(status, headers, once(mapped), served_model=served)
        return UpstreamResponse(
            200,
            forward_response_headers(response.headers),
            response.aiter_bytes(),
            close=response.aclose,
            served_model=served,
        )
