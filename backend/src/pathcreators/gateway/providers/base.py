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

    async def read_all(self) -> bytes:
        try:
            return b"".join([chunk async for chunk in self.body])
        finally:
            await self.close()


class ProviderAdapter(Protocol):
    spec: UpstreamSpec

    async def send(self, request: UpstreamRequest) -> UpstreamResponse: ...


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
