"""MobbinClient interface with a fake and a real (BLOCKED) implementation.

The credential is read server-side only and never appears in results, errors or logs.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

SECRET_NAME = "mobbin_api_key"
# docs.mobbin.com/api-reference. Overridable so tests can point at a local stub.
DEFAULT_API_URL = "https://api.mobbin.com/v1/screens/search"


class MobbinError(RuntimeError):
    """Base class. Messages are safe to show to a builder: no credential, no upstream body."""


class NotConfigured(MobbinError):
    """The Mobbin credential is absent."""


class RateLimited(MobbinError):
    """Mobbin returned 429. `retry_after` is seconds, or None if Mobbin did not say."""

    def __init__(self, retry_after: int | None):
        self.retry_after = retry_after
        super().__init__(f"Mobbin rate limited; retry after {retry_after if retry_after is not None else '?'}s")


class AuthRejected(MobbinError):
    """Mobbin returned 401 (bad/revoked key) or 403 (plan has no API access)."""

    def __init__(self, status: int):
        self.status = status
        super().__init__(f"Mobbin rejected the credential (HTTP {status})")


class UpstreamError(MobbinError):
    """Any other failure: non-2xx, network error, unparseable body."""

    def __init__(self, detail: str):
        super().__init__(f"Mobbin request failed ({detail})")


@dataclass(frozen=True)
class Screen:
    id: str
    title: str
    app: str
    image_url: str
    url_expires_at: str | None = None


class MobbinClient(ABC):
    @abstractmethod
    async def search(self, query: str, platform: str = "ios", limit: int = 5) -> list[Screen]: ...


class FakeMobbinClient(MobbinClient):
    async def search(self, query: str, platform: str = "ios", limit: int = 5) -> list[Screen]:
        canned = [
            Screen(f"fake-{i}", f"{query} #{i}", f"FakeApp{i}",
                   f"https://example.invalid/fake/{i}.png", "2099-01-01T00:00:00Z")
            for i in range(1, 4)
        ]
        return canned[:limit]


def secrets_dir() -> Path:
    """`PC_SECRETS_DIR` if set, else `<repo root>/.secrets`."""
    override = os.environ.get("PC_SECRETS_DIR")
    return Path(override) if override else Path(__file__).resolve().parents[2] / ".secrets"


def load_credential() -> str:
    path = secrets_dir() / SECRET_NAME
    try:
        value = path.read_text().strip()
    except FileNotFoundError:
        value = ""
    if not value:
        raise NotConfigured(
            f"Mobbin is not configured: {SECRET_NAME} is missing or empty in the secrets dir "
            "(.secrets/ or $PC_SECRETS_DIR). Needs an org Workspace API key (Team/Enterprise plan, ADR-003)."
        )
    return value


def parse_retry_after(value: str | None) -> int | None:
    """Retry-After is either delta-seconds or an HTTP-date (RFC 9110 §10.2.3)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return int(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, round((when - datetime.now(timezone.utc)).total_seconds()))


class RealMobbinClient(MobbinClient):
    """REST call per Mobbin docs (Team/Enterprise Workspace API key). BLOCKED: untested live."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, api_url: str | None = None):
        self._key = load_credential()  # fail fast, clear error
        self._transport = transport
        self._url = api_url or os.environ.get("MOBBIN_API_URL", DEFAULT_API_URL)

    async def search(self, query: str, platform: str = "ios", limit: int = 5) -> list[Screen]:
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=20) as c:
                r = await c.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._key}"},
                    json={"query": query, "platform": platform, "limit": limit},
                )
        except httpx.HTTPError as e:
            raise UpstreamError(type(e).__name__) from None  # drop the chain: it holds the request
        if r.status_code == 429:
            raise RateLimited(parse_retry_after(r.headers.get("Retry-After")))
        if r.status_code in (401, 403):
            raise AuthRejected(r.status_code)
        if r.is_error:
            raise UpstreamError(f"HTTP {r.status_code}")
        try:
            body = r.json()
            out = []
            for s in body.get("screens", body.get("results", [])):
                img = s.get("image") or {}
                app = s.get("app")
                out.append(Screen(str(s.get("id", "")), s.get("title", s.get("name", "")),
                                  app.get("name", "") if isinstance(app, dict) else str(app or ""),
                                  img.get("url") or s.get("image_url", ""), img.get("url_expires_at")))
        except (ValueError, AttributeError, TypeError):
            raise UpstreamError("unexpected response shape") from None
        return out


def make_client() -> MobbinClient:
    return RealMobbinClient() if os.environ.get("MOBBIN_MODE", "fake") == "real" else FakeMobbinClient()


def as_dicts(screens: list[Screen]) -> list[dict]:
    return [asdict(s) for s in screens]
