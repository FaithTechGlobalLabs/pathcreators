"""The Mobbin client behind the design gateway (ADR-003, promoted from the E02.S2 spike).

``MobbinClient`` is the interface; switching the design gateway off or to another source is a
configuration change (ADR-003 "Accepted risk"). Implementations:

* ``RealMobbinClient``: Mobbin's REST API with FaithTech's Workspace API key as a Bearer token
  (``POST /v1/screens/search``, ``POST /v1/flows/search``; docs.mobbin.com/api-reference).
  **Unverified against the live API** (no key during the build): the request follows the
  docs, and the response is read tolerantly. The fake Mobbin (``tests/fakes/mobbin``) speaks
  the same shape.
* ``FakeMobbinClient``: canned results and generated images, for a local gateway without a
  key (``mobbin_mode=auto`` locally, or ``fake``). Never used in production.
* ``UnconfiguredMobbinClient``: no key where the fake isn't allowed. Every call says so.

Rules every implementation keeps:

* **The key never leaves the server** (DES-01): not in results, errors, logs or exception
  chains (``from None``), and never sent anywhere but the API URL (images are fetched
  without it).
* **Nothing is kept** (DES-07, Mobbin terms cl. 3.2): no cache, no memo, no copy of a result
  or an image outlives the call that fetched it. ``tests/design_gateway/test_licence.py``
  checks this.
* **Errors are distinct and safe to show** (``MobbinError`` subclasses): rate limit (with
  ``retry_after``), credential rejected (401/403), not set up, anything else. None carries
  the upstream body.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2 as httpx

Kind = Literal["screen", "flow"]
Platform = Literal["ios", "android", "web"]
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
MAX_LIMIT = 24


class MobbinError(RuntimeError):
    """Base class. Messages are safe to show to a builder: no credential, no upstream body."""

    reason = "error"
    """For metrics: ``error``, ``429``, ``auth``, ``not_configured``, ``timeout``..."""


class NotConfiguredError(MobbinError):
    reason = "not_configured"

    def __init__(self) -> None:
        super().__init__("Mobbin is not set up on the design gateway yet (no organisation key).")


class RateLimitedError(MobbinError):
    """Mobbin returned 429. ``retry_after`` is seconds, or None if Mobbin did not say."""

    reason = "429"

    def __init__(self, retry_after: int | None) -> None:
        self.retry_after = retry_after
        wait = f"{retry_after}" if retry_after is not None else "?"
        super().__init__(f"Mobbin rate limited the organisation account; retry after {wait}s")


class AuthRejectedError(MobbinError):
    """Mobbin returned 401 (bad or revoked key) or 403 (the plan has no API access)."""

    reason = "auth"

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"Mobbin rejected the organisation credential (HTTP {status})")


class UpstreamError(MobbinError):
    """Any other failure: non-2xx, network error, unreadable body."""

    def __init__(self, detail: str, reason: str = "error") -> None:
        self.reason = reason
        super().__init__(f"Mobbin request failed ({detail})")


@dataclass(frozen=True)
class DesignResult:
    """One screen or flow. Lives only as long as the request that fetched it."""

    kind: Kind
    id: str
    title: str
    app: str
    platform: str
    image_url: str
    url_expires_at: str | None = None
    screens: int | None = None
    """Flows: how many screens the flow has."""
    link: str | None = None
    """The result's page on mobbin.com, when the API gives one."""

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(frozen=True)
class Image:
    data: bytes
    mime_type: str


class MobbinClient(ABC):
    name = "mobbin"
    """The ``upstream`` label in metrics and logs."""

    @abstractmethod
    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]: ...

    @abstractmethod
    async def image(self, url: str) -> Image | None:
        """The image at ``url`` if it may be fetched and is small enough; else None (link it)."""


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
        when = when.replace(tzinfo=UTC)
    return max(0, round((when - datetime.now(UTC)).total_seconds()))


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _app_name(item: dict[str, Any]) -> str:
    app = item.get("app")
    if isinstance(app, dict):
        return _text(app.get("name"))
    return _text(app) or _text(item.get("app_name"))


def _image_of(item: dict[str, Any]) -> tuple[str, str | None]:
    image = item.get("image")
    if isinstance(image, dict) and image.get("url"):
        return _text(image.get("url")), image.get("url_expires_at") or item.get("url_expires_at")
    if isinstance(image, str) and image:
        return image, item.get("url_expires_at")
    screens = item.get("screens")
    if isinstance(screens, list) and screens and isinstance(screens[0], dict):
        return _image_of(screens[0])
    return _text(item.get("image_url")), item.get("url_expires_at")


def parse_results(kind: Kind, body: Any, platform: str) -> list[DesignResult]:
    """The API's answer, read tolerantly (``screens`` / ``flows`` / ``results`` / ``data``)."""
    if not isinstance(body, dict):
        raise TypeError("expected an object")
    items = body.get(f"{kind}s", body.get("results", body.get("data", [])))
    if not isinstance(items, list):
        raise TypeError("expected a list of results")
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url, expires = _image_of(item)
        screens = item.get("screens")
        out.append(
            DesignResult(
                kind=kind,
                id=str(item.get("id", "")),
                title=_text(item.get("title")) or _text(item.get("name")),
                app=_app_name(item),
                platform=_text(item.get("platform")) or platform,
                image_url=url,
                url_expires_at=expires if isinstance(expires, str) else None,
                screens=len(screens) if kind == "flow" and isinstance(screens, list) else None,
                link=_text(item.get("url")) or _text(item.get("link")) or None,
            )
        )
    return out


def host_allowed(url: str, hosts: list[str], api_url: str) -> bool:
    """https only (plain http only for the API's own host when the API itself is plain http,
    i.e. the local fake), and the host must be listed (itself or a subdomain) or the API's."""
    try:
        parts = urlsplit(url)
        api = urlsplit(api_url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password:
        return False
    same_as_api = host == (api.hostname or "").lower() and parts.port == api.port
    if parts.scheme != "https" and not (parts.scheme == "http" == api.scheme and same_as_api):
        return False
    if same_as_api:
        return True
    return any(host == h.lower() or host.endswith("." + h.lower()) for h in hosts)


class RealMobbinClient(MobbinClient):
    """The REST API with the Workspace API key (Team/Enterprise plan)."""

    def __init__(
        self,
        key: str,
        *,
        http: httpx.AsyncClient,
        api_url: str = "https://api.mobbin.com",
        image_hosts: list[str] | None = None,
        image_max_bytes: int = 1_500_000,
    ) -> None:
        self._key = key
        self._http = http
        self._api = api_url.rstrip("/")
        self._hosts = list(image_hosts or ["mobbin.com"])
        self._max = image_max_bytes

    def __repr__(self) -> str:
        return f"RealMobbinClient(api_url={self._api!r})"

    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]:
        url = f"{self._api}/v1/{kind}s/search"
        body = {"query": query, "platform": platform, "limit": max(1, min(limit, MAX_LIMIT))}
        try:
            r = await self._http.post(
                url, headers={"Authorization": f"Bearer {self._key}"}, json=body
            )
        except httpx.TimeoutException:
            raise UpstreamError("timed out", "timeout") from None  # the chain holds the request
        except httpx.HTTPError as error:
            raise UpstreamError(type(error).__name__, "connect") from None
        if r.status_code == 429:
            raise RateLimitedError(parse_retry_after(r.headers.get("retry-after")))
        if r.status_code in (401, 403):
            raise AuthRejectedError(r.status_code)
        if r.is_error:
            raise UpstreamError(f"HTTP {r.status_code}", "5xx" if r.status_code >= 500 else "4xx")
        try:
            return parse_results(kind, r.json(), platform)
        except (ValueError, TypeError, AttributeError):
            raise UpstreamError("unexpected response shape", "invalid_response") from None

    async def image(self, url: str) -> Image | None:
        if not host_allowed(url, self._hosts, self._api):
            return None
        try:
            async with self._http.stream("GET", url) as r:
                mime = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if r.status_code != 200 or mime not in IMAGE_TYPES:
                    return None
                declared = r.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > self._max:
                    return None
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > self._max:
                        return None
                return Image(bytes(data), mime)
        except httpx.HTTPError:
            return None


# --- the built-in fake (local gateway without a key) ------------------------------------------


def solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A valid PNG of one colour, made without an imaging library."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = b"\x00" + bytes(rgb) * width
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


FAKE_APPS = ("Lumen Pay", "Harvest", "Kindred", "Northwind Shop", "Pebble", "Tidy")
FAKE_IMAGE_HOST = "https://fake-mobbin.invalid/images/"


def fake_results(kind: Kind, query: str, platform: str, limit: int) -> list[DesignResult]:
    """Deterministic, query-shaped results (the same query gives the same answer)."""
    seed = int(hashlib.sha256(f"{kind}:{query}".encode()).hexdigest()[:8], 16)
    topic = " ".join(query.split())[:60] or "screen"
    results = []
    for i in range(max(1, min(limit, MAX_LIMIT, 8))):
        app = FAKE_APPS[(seed + i) % len(FAKE_APPS)]
        rid = f"fake-{kind}-{(seed + i) % 100000:05d}"
        results.append(
            DesignResult(
                kind=kind,
                id=rid,
                title=f"{topic.capitalize()} — {app} {('screen', 'flow')[kind == 'flow']} {i + 1}",
                app=app,
                platform=platform,
                image_url=f"{FAKE_IMAGE_HOST}{rid}.png",
                url_expires_at="2099-01-01T00:00:00Z",
                screens=4 + i if kind == "flow" else None,
            )
        )
    return results


class FakeMobbinClient(MobbinClient):
    """Canned results and generated images; no network."""

    name = "fake"

    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]:
        return fake_results(kind, query, platform, limit)

    async def image(self, url: str) -> Image | None:
        if not url.startswith(FAKE_IMAGE_HOST):
            return None
        digest = hashlib.sha256(url.encode()).digest()
        return Image(solid_png(24, 48, (digest[0], digest[1], digest[2])), "image/png")


class UnconfiguredMobbinClient(MobbinClient):
    """No key, and the fake isn't allowed here: every call says Mobbin isn't set up."""

    async def search(
        self, kind: Kind, query: str, *, platform: Platform, limit: int
    ) -> list[DesignResult]:
        raise NotConfiguredError()

    async def image(self, url: str) -> Image | None:
        return None
