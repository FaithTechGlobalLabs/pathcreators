"""Mounting the design gateway in the gateway process (``gateway/app.py``).

``install_routes`` adds ``/design/mcp`` and ``/design/status`` when the app is built;
``running`` builds the collaborators in the gateway's lifespan and runs the MCP session
manager. Defaults:

==================  ===========================================================================
Collaborator        Default
==================  ===========================================================================
access              the AI gateway's pipeline **before** its AI quota step: the same token,
                    builder, team, window and close checks, and the same cached answers (so
                    Redis invalidation reaches both)
limits              ``RedisDesignLimiter`` with Redis; ``MemoryDesignLimiter`` without (local)
quotas              ``DbDesignQuotaSource`` (the event's ``quota_design_requests``)
Mobbin              ``make_client``: the real API with ``.secrets/mobbin_api_key``; the fake
                    locally without it; "not set up" in staging and production without it
metering            ``DesignUsageWriter`` with a database; in memory without
extra tools         every ``<feature>/gateway_mcp.py`` (``extensions.py``); a broken one is
                    left out and logged, never stopping the gateway
==================  ===========================================================================

Staging and production fail closed when the limits can't be checked (Redis down); local and
test fail open with an error log, like the AI quota step.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2 as httpx
import structlog
from fastapi import FastAPI
from redis.asyncio import Redis
from starlette.requests import Request
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from pathcreators.db.session import Database
from pathcreators.design_gateway.extensions import ToolHost, open_providers
from pathcreators.design_gateway.limits import (
    DesignLimiter,
    MemoryDesignLimiter,
    RedisDesignLimiter,
)
from pathcreators.design_gateway.server import (
    MCP_PATH,
    STATUS_PATH,
    DesignMCPEndpoint,
    status_endpoint,
)
from pathcreators.design_gateway.service import (
    DbDesignQuotaSource,
    DesignGateway,
    DesignQuotaSource,
    StaticDesignQuotas,
    db_seed,
    zero_seed,
)
from pathcreators.design_gateway.settings import DesignGatewaySettings
from pathcreators.gateway.access.pipeline import AccessPipeline
from pathcreators.gateway.metering.design import (
    DesignUsageSink,
    DesignUsageWriter,
    MemoryDesignUsage,
)
from pathcreators.integrations.mobbin import (
    MobbinClient,
    MobbinSettings,
    UnconfiguredMobbinClient,
    check_mode,
    make_client,
)
from pathcreators.observability.catalog import gateway_metrics
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)


@dataclass
class DesignOverrides:
    """What tests and the local demo inject; ``None`` keeps the default."""

    mobbin: MobbinClient | None = None
    limiter: DesignLimiter | None = None
    quotas: DesignQuotaSource | None = None
    usage: DesignUsageSink | None = None
    http_client: httpx.AsyncClient | None = None
    """For the real Mobbin client (tests point it at the fake Mobbin)."""


class _MCP:
    """An ASGI app (not a function, so Starlette passes the raw ASGI call through) that
    forwards to the endpoint built in the lifespan."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        endpoint: DesignMCPEndpoint = scope["app"].state.design_endpoint
        await endpoint(scope, receive, send)


TOOLS = ("search_screens", "search_flows")


def declare_metrics() -> None:
    """Zero the design request series at start-up, so the first error is an increase."""
    requests = gateway_metrics().requests
    for tool in TOOLS:
        for status_class in ("2xx", "5xx", "denied"):
            requests.labels(gateway="design", route=tool, status_class=status_class)


def install_routes(app: FastAPI) -> None:
    """Add the design gateway's routes (before the gateway's catch-all 404)."""
    declare_metrics()
    app.router.routes.append(Route(MCP_PATH, endpoint=_MCP(), methods=["GET", "POST", "DELETE"]))

    async def status(request: Request) -> object:
        return await status_endpoint(request)

    app.router.routes.append(Route(STATUS_PATH, endpoint=status, methods=["GET"]))


class ImageLogFilter(logging.Filter):
    """The HTTP client logs every request's URL. A result image's URL names the result (and
    may carry a signature), and results are not kept (DES-07): for Mobbin's hosts, log only
    the host. Other requests (the AI gateway's upstreams) are left alone."""

    def __init__(self) -> None:
        super().__init__()
        self.hosts: set[str] = set()

    def _mobbin(self, host: str) -> bool:
        return any(host == h or host.endswith("." + h) for h in self.hosts)

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 2 and str(record.msg).startswith("HTTP"):
            parts = urlsplit(str(args[1]))
            host = (parts.hostname or "").lower()
            if self._mobbin(host) and not parts.path.rstrip("/").endswith("/search"):
                record.args = (args[0], f"{parts.scheme}://{parts.netloc}/[result]", *args[2:])
        return True


_LOG_FILTER = ImageLogFilter()


def _mobbin_http(settings: MobbinSettings, trust_env: bool) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.mobbin_timeout_seconds, connect=5.0),
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
        follow_redirects=False,
        trust_env=trust_env,
    )


@asynccontextmanager
async def running(
    app: FastAPI,
    *,
    settings: Settings,
    access: AccessPipeline,
    database: Database | None,
    redis: Redis | None,
    trust_env: bool = False,
    overrides: DesignOverrides | None = None,
) -> AsyncIterator[DesignGateway]:
    o = overrides or DesignOverrides()
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)
    disabled: str | None = None
    try:
        mobbin_settings = get_settings(MobbinSettings)
        design = get_settings(DesignGatewaySettings)
        if o.mobbin is None:
            check_mode(mobbin_settings, settings.environment)  # MobbinConfigError
    except Exception as error:  # any design configuration error, see below
        # The AI gateway keeps serving: design is switched off and says so (tool calls,
        # /design/status), and the error is logged for the operators.
        disabled = f"{type(error).__name__}: {str(error)[:300]}"
        log.error("design_gateway.disabled", reason=disabled)
        mobbin_settings = MobbinSettings.model_construct()
        design = DesignGatewaySettings.model_construct()
    _LOG_FILTER.hosts.update(
        h.lower()
        for h in [
            *mobbin_settings.mobbin_image_hosts,
            urlsplit(mobbin_settings.mobbin_api_url).hostname,
        ]
        if h
    )
    if _LOG_FILTER not in logging.getLogger("httpx2").filters:
        logging.getLogger("httpx2").addFilter(_LOG_FILTER)
    http = o.http_client or _mobbin_http(mobbin_settings, trust_env)
    owns_http = o.http_client is None
    mobbin = o.mobbin or (
        UnconfiguredMobbinClient()
        if disabled
        else make_client(mobbin_settings, settings.environment, http)
    )
    limiter = o.limiter or (
        RedisDesignLimiter(redis) if redis is not None else MemoryDesignLimiter()
    )
    quotas = o.quotas or (
        DbDesignQuotaSource(database.session) if database is not None else StaticDesignQuotas()
    )
    writer = None
    usage = o.usage
    if usage is None:
        if database is not None:
            writer = DesignUsageWriter(
                database.session, flush_seconds=design.design_metering_flush_seconds
            )
            await writer.start()
            usage = writer
        else:
            usage = MemoryDesignUsage()
    gateway = DesignGateway(
        access=access,
        limiter=limiter,
        quotas=quotas,
        mobbin=mobbin,
        usage=usage,
        seed=db_seed(database.session) if database is not None else zero_seed,
        settings=design,
        fail_open=not deployed,
        disabled=disabled,
    )
    tools = AsyncExitStack()  # other features' tools (extensions.py); never raises
    endpoint = DesignMCPEndpoint(
        gateway,
        await open_providers(tools, ToolHost(settings=settings, database=database, redis=redis)),
    )
    app.state.design_gateway = gateway
    app.state.design_endpoint = endpoint
    if gateway.mobbin_mode == "not_configured" and deployed:
        log.warning(
            "design_gateway.mobbin_not_configured",
            mobbin="not_configured",
            fix="add the mobbin_api_key secret (Mobbin Workspace API key, ADR-003)",
        )
    log.info(
        "design_gateway.start",
        mobbin=gateway.mobbin_mode,
        limits="redis" if isinstance(limiter, RedisDesignLimiter) else type(limiter).__name__,
        org_requests_per_minute=design.design_org_requests_per_minute,
        team_requests_per_minute=design.design_team_requests_per_minute,
    )
    try:
        async with tools, endpoint.manager.run():
            yield gateway
    finally:
        if writer is not None:
            await writer.stop()
        if owns_http:
            await http.aclose()
