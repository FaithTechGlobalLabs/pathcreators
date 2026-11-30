"""The provider-adapter interface (C-12, GW-12, ADR-008).

Every adapter takes an Anthropic Messages request and returns an Anthropic-format response:
a status, headers, and an async byte stream. The pool only ever talks to this interface, so
adding an upstream type (cloud Claude, a translated provider: E06.S7) means writing one
adapter and registering it (``registry.py``), nothing else.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2 as httpx

from pathcreators.domain.upstreams.spec import UpstreamSpec


class AdapterUnavailableError(RuntimeError):
    """The adapter can't serve at all right now: no credential, not built yet. The pool moves
    on to the next upstream. Messages name things, never secrets."""


class CredentialStoreUnavailableError(AdapterUnavailableError):
    """The credential store (Postgres) couldn't be read, and no earlier value is known: a
    problem on our side, not the upstream's, so no circuit opens (E14.S6 R-24)."""


class UpstreamStreamError(Exception):
    """The upstream stream was malformed or ended before the response was complete."""


@dataclass(frozen=True)
class UpstreamRequest:
    """One Messages API call, as the gateway received it (after the model policy).

    ``raw`` is the exact request body; ``body`` the parsed object. An adapter that leaves the
    model alone forwards ``raw`` byte for byte, so unknown fields and betas reach the
    upstream untouched.
    """

    path: str
    raw: bytes
    body: Mapping[str, Any]
    headers: Mapping[str, str]
    """Incoming headers, lower-cased. Adapters choose what to forward (``headers.py``)."""
    query: str = ""

    @property
    def model(self) -> str:
        value = self.body.get("model")
        return value if isinstance(value, str) else ""

    @property
    def stream(self) -> bool:
        return bool(self.body.get("stream"))

    @property
    def uses_tools(self) -> bool:
        return bool(self.body.get("tools"))


BYTES_PER_TOKEN = 4
"""Rough request size in tokens for the context-window gate (no tokenizer on the hot path)."""
IMAGE_TOKENS = 1_600
"""What one image costs in context, whatever its base64 size (about Anthropic's maximum)."""
DOCUMENT_TOKENS = 4_000
"""A fixed allowance per attached document (PDF), instead of counting its base64 bytes."""


def _media(content: object) -> tuple[int, int, int]:
    """Base64 bytes, images and documents in a content list (tool results included)."""
    size = images = documents = 0
    if not isinstance(content, list):
        return 0, 0, 0
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind in ("image", "document"):
            source = block.get("source")
            data = source.get("data") if isinstance(source, dict) else None
            if isinstance(data, str):
                size += len(data)
            if kind == "image":
                images += 1
            else:
                documents += 1
        elif kind == "tool_result":
            inner = _media(block.get("content"))
            size, images, documents = size + inner[0], images + inner[1], documents + inner[2]
    return size, images, documents


def estimate_tokens(request: UpstreamRequest) -> int:
    """Context the request needs: its text at ~4 bytes per token, plus a fixed cost per image
    and document (their base64 bytes are not text and would wildly over-count)."""
    size = images = documents = 0
    for message in request.body.get("messages") or []:
        if isinstance(message, dict):
            found = _media(message.get("content"))
            size, images, documents = size + found[0], images + found[1], documents + found[2]
    text = max(0, len(request.raw) - size)
    return text // BYTES_PER_TOKEN + images * IMAGE_TOKENS + documents * DOCUMENT_TOKENS


async def _noop() -> None:
    return None


async def once(data: bytes) -> AsyncIterator[bytes]:
    yield data


@dataclass
class UpstreamResponse:
    status: int
    headers: dict[str, str]
    body: AsyncIterator[bytes]
    close: Callable[[], Awaitable[None]] = _noop
    served_model: str = ""
    usage_estimated: bool = False
    """The upstream reported no token usage, so the usage in the answer is an estimate (a
    translated provider; set once the body has been read)."""

    async def read_all(self) -> bytes:
        try:
            return b"".join([chunk async for chunk in self.body])
        finally:
            await self.close()


class ProviderAdapter(Protocol):
    spec: UpstreamSpec

    async def send(self, request: UpstreamRequest) -> UpstreamResponse: ...


class ProbingAdapter(ProviderAdapter, Protocol):
    async def probe(self) -> int:
        """A free health check; returns the HTTP status (``prober.py``)."""
        ...


DEFAULT_PROBE_MODEL = "claude-haiku-4-5"


def probe_model(spec: UpstreamSpec) -> str:
    """The model a health probe names: ``settings.probe_model``, else the first exact model
    the upstream lists, else its mapping of a small default."""
    if spec.settings.get("probe_model"):
        return str(spec.settings["probe_model"])
    exact = [m for m in spec.models if not any(c in m for c in "*?[")]
    return spec.served_model(exact[0] if exact else DEFAULT_PROBE_MODEL)


PROBE_MESSAGES = [{"role": "user", "content": "ping"}]


class CredentialResolver(Protocol):
    """Opens an upstream's credential, in memory, for one call."""

    async def secret_for(self, credential_id: uuid.UUID) -> str: ...


class StaticCredentialResolver:
    """Credentials held in memory (tests, the local demo). Values are never logged."""

    def __init__(self, secrets: Mapping[uuid.UUID, str]) -> None:
        self._secrets = dict(secrets)

    def __repr__(self) -> str:
        return f"StaticCredentialResolver({len(self._secrets)} credentials)"

    async def secret_for(self, credential_id: uuid.UUID) -> str:
        try:
            return self._secrets[credential_id]
        except KeyError:
            raise AdapterUnavailableError(f"credential {credential_id} is not available") from None


@dataclass
class AdapterContext:
    """What an adapter factory gets besides its upstream: shared HTTP client, credentials."""

    client: httpx.AsyncClient
    credentials: CredentialResolver
    extra: dict[str, Any] = field(default_factory=dict)


AdapterFactory = Callable[[UpstreamSpec, AdapterContext], ProviderAdapter]
