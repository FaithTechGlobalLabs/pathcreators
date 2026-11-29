"""Error reporting for the web app, through the API.

The browser never learns the real DSN and never talks to Sentry directly. It asks
``GET /api/observability/client-config`` whether reporting is on, then the Sentry browser
SDK posts envelopes to ``POST /api/observability/sentry-tunnel`` on our own origin. The
tunnel replaces the envelope's DSN with the configured one and forwards it to that one
project only, so it cannot be used to relay data anywhere else. Same-origin also means no
CSP or ad-blocker exceptions.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

import structlog

log = structlog.get_logger(__name__)

TUNNEL_PATH = "/api/observability/sentry-tunnel"
# What the browser SDK is given instead of the real DSN. Reserved domain: never resolves.
BROWSER_PLACEHOLDER_DSN = "https://browser@sentry.invalid/0"
MAX_ENVELOPE_BYTES = 512 * 1024
FORWARD_TIMEOUT_SECONDS = 5.0


class InvalidDsnError(ValueError):
    pass


class InvalidEnvelopeError(ValueError):
    pass


@dataclass(frozen=True)
class Dsn:
    raw: str
    scheme: str
    public_key: str
    host: str
    path_prefix: str
    project_id: str

    @classmethod
    def parse(cls, raw: str) -> Dsn:
        parts = urlsplit(raw.strip())
        project_id = parts.path.rstrip("/").rsplit("/", 1)[-1]
        if parts.scheme not in ("http", "https") or not parts.hostname or not parts.username:
            raise InvalidDsnError("sentry_dsn must look like https://<key>@<host>/<project>")
        if not project_id.isdigit():
            raise InvalidDsnError("sentry_dsn must end in a numeric project id")
        prefix = parts.path.rstrip("/").rsplit("/", 1)[0]
        return cls(
            raw=raw.strip(),
            scheme=parts.scheme,
            public_key=parts.username,
            host=parts.netloc.rsplit("@", 1)[-1],
            path_prefix=prefix,
            project_id=project_id,
        )

    @property
    def envelope_url(self) -> str:
        return f"{self.scheme}://{self.host}{self.path_prefix}/api/{self.project_id}/envelope/"


# What the browser may send: errors, SDK client reports and release-health sessions.
# Transactions, replays, attachments, profiles, logs and anything new are dropped.
ALLOWED_ITEM_TYPES = frozenset({"event", "client_report", "session"})


def _split_items(rest: bytes) -> list[tuple[dict[str, object], bytes]]:
    """Envelope items: a JSON header line, then ``length`` bytes (or one line) of payload."""
    items: list[tuple[dict[str, object], bytes]] = []
    while rest.strip():
        line, _, rest = rest.partition(b"\n")
        if not line.strip():
            continue
        try:
            header = json.loads(line)
        except ValueError:
            raise InvalidEnvelopeError("item header is not JSON") from None
        if not isinstance(header, dict):
            raise InvalidEnvelopeError("item header is not an object")
        length = header.get("length")
        if isinstance(length, int) and length >= 0:
            if length > len(rest):
                raise InvalidEnvelopeError("item shorter than its length")
            payload, rest = rest[:length], rest[length:].removeprefix(b"\n")
        else:
            payload, _, rest = rest.partition(b"\n")
        items.append((header, payload))
    return items


def rewrite_envelope(body: bytes, dsn: Dsn) -> bytes | None:
    """Point an envelope at our project: replace the header's ``dsn`` and keep only the
    allowed item types. Returns None when nothing allowed is left (nothing to forward)."""
    if len(body) > MAX_ENVELOPE_BYTES:
        raise InvalidEnvelopeError("envelope too large")
    header_line, _, rest = body.partition(b"\n")
    try:
        header = json.loads(header_line)
    except ValueError:
        raise InvalidEnvelopeError("envelope header is not JSON") from None
    if not isinstance(header, dict):
        raise InvalidEnvelopeError("envelope header is not an object")
    header["dsn"] = dsn.raw
    kept = [(h, p) for h, p in _split_items(rest) if h.get("type") in ALLOWED_ITEM_TYPES]
    if not kept:
        return None
    lines = [json.dumps(header, separators=(",", ":")).encode()]
    for item_header, payload in kept:
        item_header = {**item_header, "length": len(payload)}
        lines += [json.dumps(item_header, separators=(",", ":")).encode(), payload]
    return b"\n".join(lines) + b"\n"


def _post(url: str, body: bytes, public_key: str) -> int:
    request = urllib.request.Request(  # noqa: S310 - URL comes from our own DSN setting
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-sentry-envelope",
            "X-Sentry-Auth": (
                f"Sentry sentry_version=7, sentry_key={public_key}, "
                "sentry_client=pathcreators-tunnel/1"
            ),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=FORWARD_TIMEOUT_SECONDS) as response:  # noqa: S310
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


async def forward_envelope(body: bytes, dsn: Dsn) -> int:
    """Forward a browser envelope to the configured project. Returns the upstream status
    (204 without a request when no allowed item is left)."""
    rewritten = rewrite_envelope(body, dsn)
    if rewritten is None:
        return 204
    try:
        return await asyncio.to_thread(_post, dsn.envelope_url, rewritten, dsn.public_key)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("sentry.tunnel_forward_failed", error=type(exc).__name__)
        return 502
