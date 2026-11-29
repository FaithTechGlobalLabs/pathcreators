"""Read a request body with a hard size limit, and the few metadata fields we need from it."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from starlette.requests import Request


class BodyTooLarge(Exception):  # noqa: N818
    pass


class BodyNotJson(Exception):  # noqa: N818
    pass


async def read_limited(request: Request, limit: int) -> bytes:
    """The whole body, or ``BodyTooLarge`` as soon as it passes ``limit`` bytes (checked
    against ``Content-Length`` first, then while reading, for chunked uploads)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise BodyTooLarge
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise BodyTooLarge
        chunks.append(chunk)
    return b"".join(chunks)


class BodyAmbiguous(Exception):  # noqa: N818
    """A key appears twice in one object (or a non-standard number like NaN is used)."""


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise BodyAmbiguous
    return dict(pairs)


def _no_constants(name: str) -> Any:
    raise BodyAmbiguous


def parse_object(raw: bytes) -> dict[str, Any]:
    """The JSON object in ``raw``. Errors never carry any of the body.

    **Duplicate keys are refused, at every level** (``BodyAmbiguous``, answered 400). Python
    keeps the last of two ``"model"`` keys while another parser may keep the first, so a body
    like ``{"model": "claude-…", "model": "other"}`` could pass the allow-list here and be
    served as the other model upstream. Refusing ambiguity lets the gateway keep forwarding
    the body exactly as received (unknown fields, betas and key order untouched) instead of
    re-serialising it; that choice also leaves prompt caching unaffected. ``NaN`` and
    ``Infinity`` are refused for the same reason (not JSON; parsers disagree).
    """
    try:
        value = json.loads(raw, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except BodyAmbiguous:
        raise
    except (ValueError, UnicodeDecodeError):
        raise BodyNotJson from None
    if not isinstance(value, dict):
        raise BodyNotJson
    return value


_MODEL_NAME = re.compile(r"^[A-Za-z0-9._:@/\[\]\-]{1,128}$")


def safe_model_name(value: object) -> str:
    """A model id fit for logs and messages, or ``<invalid>``. The model field is the one
    piece of the body we record (GW-10 metadata); this keeps anything else out of it."""
    return value if isinstance(value, str) and _MODEL_NAME.match(value) else "<invalid>"


def extract_token(headers: Mapping[str, str]) -> str | None:
    """Claude Code sends an ``apiKeyHelper`` value as both ``x-api-key`` and ``Authorization:
    Bearer`` (ADR-001); either is accepted."""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return headers.get("x-api-key") or None
