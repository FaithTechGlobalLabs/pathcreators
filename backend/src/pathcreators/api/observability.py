"""Browser error reporting (config + tunnel) and a debug endpoint. Not in the OpenAPI client:
the web app calls these with plain ``fetch`` from ``features/error-reporting``."""

from __future__ import annotations

import asyncio
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, Request, Response

from pathcreators import __version__
from pathcreators.observability.browser import (
    BROWSER_PLACEHOLDER_DSN,
    MAX_ENVELOPE_BYTES,
    TUNNEL_PATH,
    Dsn,
    InvalidDsnError,
    InvalidEnvelopeError,
    forward_envelope,
)
from pathcreators.observability.settings import ObservabilitySettings
from pathcreators.security.auth.ratelimit import (
    InMemoryRateLimiter,
    RateLimiter,
    RateLimitUnavailableError,
)
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)
WINDOW_SECONDS = 60
SLOT_WAIT_SECONDS = 2.0

router = APIRouter(prefix="/api/observability", tags=["observability"], include_in_schema=False)


def _obs(request: Request) -> ObservabilitySettings:
    obs = getattr(request.app.state, "observability", None)
    return obs if isinstance(obs, ObservabilitySettings) else get_settings(ObservabilitySettings)


def _dsn(request: Request) -> Dsn | None:
    obs = _obs(request)
    if not getattr(request.app.state, "sentry_enabled", False) or obs.sentry_dsn is None:
        return None
    try:
        return Dsn.parse(obs.sentry_dsn.get_secret_value())
    except InvalidDsnError:
        return None


def _limiter(request: Request) -> RateLimiter | None:
    """The sign-in limiter (Redis in clusters, failing closed outside local/test). Without
    it (the auth lifespan did not run) only local and test fall back to memory."""
    auth = getattr(request.app.state, "auth", None)
    if auth is not None:
        limiter: RateLimiter = auth.limiter
        return limiter
    settings: Settings = request.app.state.settings
    if settings.environment not in (Environment.LOCAL, Environment.TEST):
        return None
    fallback = getattr(request.app.state, "sentry_tunnel_limiter", None)
    if fallback is None:
        fallback = request.app.state.sentry_tunnel_limiter = InMemoryRateLimiter()
    return fallback


async def _within_limits(request: Request, obs: ObservabilitySettings) -> None:
    limiter = _limiter(request)
    if limiter is None:
        raise HTTPException(status_code=503, detail="error reporting is busy")
    ip = request.client.host if request.client else "unknown"
    try:
        # Global first: a flood from many IPs must not reach Sentry either.
        allowed = await limiter.hit(
            "sentry-tunnel:all", obs.sentry_tunnel_limit_global, WINDOW_SECONDS
        ) and await limiter.hit(
            f"sentry-tunnel:ip:{ip}", obs.sentry_tunnel_limit_per_ip, WINDOW_SECONDS
        )
    except RateLimitUnavailableError:
        raise HTTPException(status_code=503, detail="error reporting is busy") from None
    if not allowed:
        raise HTTPException(status_code=429, headers={"Retry-After": str(WINDOW_SECONDS)})


@router.get("/client-config")
async def client_config(request: Request, response: Response) -> dict[str, Any]:
    """Whether the web app should report errors, and where to (our own tunnel)."""
    response.headers["Cache-Control"] = "no-store"
    settings: Settings = request.app.state.settings
    obs = _obs(request)
    if _dsn(request) is None:
        return {"sentry": {"enabled": False}}
    return {
        "sentry": {
            "enabled": True,
            "dsn": BROWSER_PLACEHOLDER_DSN,
            "tunnel": TUNNEL_PATH,
            "environment": settings.environment.value,
            "release": obs.sentry_release or __version__,
        }
    }


@router.post("/sentry-tunnel")
async def sentry_tunnel(request: Request) -> Response:
    """Forward a Sentry envelope from the web app to our project (and only ours): rate
    limited per IP and globally, a few at a time, and only event, client_report and
    session items."""
    dsn = _dsn(request)
    if dsn is None:
        raise HTTPException(status_code=404)
    await _within_limits(request, _obs(request))  # before reading the body
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_ENVELOPE_BYTES:
        raise HTTPException(status_code=413)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_ENVELOPE_BYTES:
            raise HTTPException(status_code=413)
    slots: asyncio.Semaphore = request.app.state.sentry_tunnel_slots
    try:
        await asyncio.wait_for(slots.acquire(), SLOT_WAIT_SECONDS)
    except TimeoutError:
        log.warning("sentry.tunnel_busy")
        raise HTTPException(status_code=503, detail="error reporting is busy") from None
    try:
        status = await forward_envelope(bytes(body), dsn)
    except InvalidEnvelopeError:
        raise HTTPException(status_code=400, detail="not a Sentry envelope") from None
    finally:
        slots.release()
    return Response(status_code=200 if 200 <= status < 300 else 502)


@router.post("/debug/error")
async def debug_error(request: Request) -> None:
    """Raise on purpose, to check that errors reach Sentry. Off unless
    ``observability_debug_endpoints`` (local staging only)."""
    if not _obs(request).observability_debug_endpoints:
        raise HTTPException(status_code=404)
    raise RuntimeError("observability debug error: raised on purpose")
