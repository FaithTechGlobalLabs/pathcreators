"""The AI gateway: a separate ASGI app and process (``gateway`` role, implementation plan §3).

Claude Code points ``ANTHROPIC_BASE_URL`` here, with an ``apiKeyHelper`` that prints the
builder token. Each request runs the access pipeline (token → builder → team approved →
event window), then the streaming proxy forwards it to an upstream from the pool, with the
upstream key taken from the encrypted credential store. Devices never hold upstream keys
(GW-04); no content is logged (GW-10).

Design gateway (E10.S1): ``/design/mcp`` is a hosted MCP server (official SDK, Streamable
HTTP) for Mobbin inspiration with the organisation account. It runs the same access checks
(the pipeline before the AI quota step) and its own design quota and licence limits; see
``design_gateway/``.

Quotas (E06.S3): the pipeline ends with the quota step (team budget, event spend cap, rate
limit; live counters in Redis), and the usage sink is ``MeteringSink``: it prices each request,
settles the team's quota and writes records in batches. See ``gateway/quota`` and
``gateway/metering``.

Run it locally (it reads ``.secrets/`` like the API)::

    cd backend
    uv run uvicorn pathcreators.gateway.app:create_app --factory --host 127.0.0.1 --port 58100

In containers, ``docker/entrypoint.sh gateway`` starts it. Every check reads the database:
builder tokens through E06.S1's verifier, then the builder, the team and the event window
(``default_pipeline``). Tests can pass ``access=`` with a test double.

**Middleware extension point.** A feature that needs to see every gateway request adds one
private file, ``<feature>/gateway_middleware.py``, with ``def install(app: FastAPI) -> None``
(and optionally ``ORDER: int``, default 100; lower installs first); nothing here is edited.
``create_app`` imports every module called ``gateway_middleware`` (``load_gateway_middlewares``,
the way ``load_jobs`` finds ``jobs`` modules) and calls each ``install`` in (``ORDER``, name)
order, inside the request-id middleware. A module that fails to import, or an ``install`` that
raises, stops the gateway from starting. Today: ``alerts/gateway_middleware.py`` (hashed
client networks per builder token, E12.S3).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from importlib import import_module
from types import ModuleType
from typing import Any

import anyio
import httpx2 as httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from redis.asyncio import Redis
from redis.exceptions import RedisError

from pathcreators import __version__
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway import wiring as design_wiring
from pathcreators.discovery import walk_modules
from pathcreators.domain.pricing.service import DbPriceSource, StaticPriceSource
from pathcreators.domain.upstreams.service import (
    DbUpstreamSource,
    StaticUpstreamSource,
    UpstreamSource,
)
from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from pathcreators.gateway.access.invalidation import AccessCacheListener
from pathcreators.gateway.access.pipeline import AccessPipeline, TokenVerifier, standard_pipeline
from pathcreators.gateway.access.stub import UnavailableLookups
from pathcreators.gateway.metering.settings import MeteringSettings
from pathcreators.gateway.metering.sink import MeteringSink, PriceSource
from pathcreators.gateway.metering.writer import BufferedUsageWriter
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    CredentialResolver,
)
from pathcreators.gateway.providers.credentials import StoreCredentialResolver
from pathcreators.gateway.providers.health import HealthStore, MemoryHealthStore, RedisHealthStore
from pathcreators.gateway.providers.live import LivePool
from pathcreators.gateway.providers.policy import PolicySource, StaticPolicySource
from pathcreators.gateway.providers.prober import HealthProber
from pathcreators.gateway.providers.routing import (
    DbPolicySource,
    RedisRoutingVersion,
    RoutingVersion,
)
from pathcreators.gateway.providers.settings import GatewayProviderSettings
from pathcreators.gateway.proxy.errors import GATEWAY_MESSAGES, GatewayError
from pathcreators.gateway.proxy.metrics import declare
from pathcreators.gateway.proxy.privacy import install_sentry_scrubber
from pathcreators.gateway.proxy.service import ProxyService
from pathcreators.gateway.proxy.settings import GatewayProxySettings
from pathcreators.gateway.proxy.usage import LogUsageSink, UsageSink
from pathcreators.gateway.quota.service import (
    DbQuotaSource,
    QuotaHooks,
    QuotaSettler,
    QuotaSource,
    QuotaStep,
)
from pathcreators.gateway.quota.settings import QuotaSettings
from pathcreators.gateway.quota.store import MemoryQuotaStore, QuotaStore, RedisQuotaStore
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.observability.logging import configure_logging
from pathcreators.observability.request_id import RequestContextMiddleware
from pathcreators.observability.setup import install_observability
from pathcreators.security.credentials import CredentialStore, MasterKeyError
from pathcreators.security.credentials.settings import CredentialSettings
from pathcreators.security.device.lookup import builder_token_verifier
from pathcreators.security.device.settings import DeviceAuthConfigError, DeviceAuthSettings
from pathcreators.settings import Environment, Settings, check_deployment, get_settings

log = structlog.get_logger(__name__)

ROUTES = ("/v1/messages", "/v1/messages/count_tokens")
MIDDLEWARE_MODULE = "gateway_middleware"
DEFAULT_MIDDLEWARE_ORDER = 100


def load_gateway_middlewares() -> list[ModuleType]:
    """Every ``<feature>/gateway_middleware.py`` under ``pathcreators``, in install order
    (``ORDER``, then module name). Each must define ``install(app)``."""
    import pathcreators

    found: list[ModuleType] = []
    for name in walk_modules(pathcreators):
        if name.split(".")[-1] != MIDDLEWARE_MODULE:
            continue
        module = import_module(name)
        if not callable(getattr(module, "install", None)):
            raise GatewayConfigError(f"{name} must define install(app)")
        found.append(module)
    return sorted(
        found, key=lambda m: (int(getattr(m, "ORDER", DEFAULT_MIDDLEWARE_ORDER)), m.__name__)
    )


def install_gateway_middlewares(app: FastAPI) -> list[str]:
    """Install every registered gateway middleware on ``app``. Returns their module names."""
    installed = []
    for module in load_gateway_middlewares():
        module.install(app)
        installed.append(module.__name__)
    return installed


class GatewayConfigError(RuntimeError):
    """The gateway is misconfigured for where it runs. It refuses to start."""


class NoCredentialStore:
    """Used when the master key or the database is missing: every upstream is unavailable."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def secret_for(self, credential_id: Any) -> str:
        raise AdapterUnavailableError(f"credential store unavailable: {self.reason}")


def check_gateway_deployment(settings: Settings) -> None:
    check_deployment(settings)
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)
    if deployed and settings.redis_url is None:
        raise GatewayConfigError(
            f"redis_url is required for the gateway in {settings.environment.value}: replicas "
            "share upstream health through it"
        )


def default_pipeline(settings: Settings, database: Database | None) -> AccessPipeline:
    """token → builder → team approved → event window, all from the database.

    Builder tokens are checked by E06.S1's verifier (``security/device/lookup.py``), which
    caches a good answer for ``builder_token_cache_seconds`` (10 s). The builder, team and
    window answers are cached for **the same time**, never longer, so a revocation, a
    rejected team or a removed builder takes effect within that bound, whichever check
    notices it first.

    Without a database, or without the ``builder_token_pepper`` secret, tokens can't be
    checked: locally the gateway fails closed (every token gets 401); in staging and
    production it refuses to start.
    """
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)
    pending = UnavailableLookups()
    if database is None:
        if deployed:
            raise GatewayConfigError("database_url is required to check builder tokens")
        log.error("gateway.tokens_unchecked", reason="database_url is not configured")
        return standard_pipeline(
            tokens=pending, builders=pending, teams=pending, windows=_NoWindows()
        )
    device = get_settings(DeviceAuthSettings)
    ttl = device.builder_token_cache_seconds
    tokens: TokenVerifier
    try:
        tokens = builder_token_verifier(database.session, device)
    except DeviceAuthConfigError as error:
        if deployed:
            raise GatewayConfigError(str(error)) from None
        log.error("gateway.tokens_unchecked", reason=str(error))
        tokens = pending
    return standard_pipeline(
        tokens=tokens,
        builders=DbBuilderDirectory(database.session, ttl_seconds=ttl),
        teams=DbTeamDirectory(database.session, ttl_seconds=ttl),
        windows=DbEventWindows(database.session, ttl_seconds=ttl),
    )


def _http_client(provider: GatewayProviderSettings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=provider.gateway_upstream_connect_timeout_seconds,
            read=provider.gateway_upstream_read_timeout_seconds,
            write=provider.gateway_upstream_write_timeout_seconds,
            pool=provider.gateway_upstream_pool_timeout_seconds,
        ),
        limits=httpx.Limits(
            max_connections=provider.gateway_upstream_max_connections,
            max_keepalive_connections=100,
        ),
        trust_env=provider.gateway_upstream_trust_env,
        follow_redirects=False,
    )


def create_app(
    settings: Settings | None = None,
    *,
    access: AccessPipeline | None = None,
    upstreams: UpstreamSource | None = None,
    credentials: CredentialResolver | None = None,
    policies: PolicySource | None = None,
    usage: UsageSink | None = None,
    http_client: Callable[[], httpx.AsyncClient] | None = None,
    redis: Redis | None = None,
    health: HealthStore | None = None,
    database_settings: DatabaseSettings | None = None,
    quotas: QuotaSource | None = None,
    quota_store: QuotaStore | None = None,
    prices: PriceSource | None = None,
    routing_version: RoutingVersion | None = None,
    design: design_wiring.DesignOverrides | None = None,
) -> FastAPI:
    """Build the gateway. Every collaborator can be injected (tests, the local demo); the
    defaults read the database, Redis and the credential store from settings."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.json_logs)
    check_gateway_deployment(settings)
    provider = get_settings(GatewayProviderSettings)
    proxy = get_settings(GatewayProxySettings)
    quota_settings = get_settings(QuotaSettings)
    metering = get_settings(MeteringSettings)
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One exit stack: whatever started is stopped in reverse order, also when start-up
        # fails half way (a crash must not leave the prober or a writer running).
        async with AsyncExitStack() as stack:
            stack.callback(log.info, "gateway.stop")
            await _started(app, stack)
            yield

    async def _started(app: FastAPI, stack: AsyncExitStack) -> None:
        database = Database.from_settings(
            database_settings or get_settings(DatabaseSettings), serving=True
        )
        if database is not None:
            stack.push_async_callback(database.dispose)
        client = http_client() if http_client else _http_client(provider)
        stack.push_async_callback(client.aclose)
        redis_client = redis
        if redis_client is None and settings.redis_url is not None:
            redis_client = Redis.from_url(
                settings.redis_url.get_secret_value(), socket_timeout=1, socket_connect_timeout=1
            )
            stack.push_async_callback(redis_client.aclose)  # ours to close
        store: HealthStore = health or (
            RedisHealthStore(redis_client) if redis_client is not None else MemoryHealthStore()
        )

        resolver = credentials
        if resolver is None:
            if database is None:
                resolver = NoCredentialStore("database_url is not configured")
            else:
                try:
                    keyring = get_settings(CredentialSettings).keyring()
                    resolver = StoreCredentialResolver(
                        CredentialStore(keyring),
                        database.session,
                        ttl_seconds=provider.gateway_credential_cache_seconds,
                    )
                except MasterKeyError as error:
                    log.error("gateway.credentials_unavailable", reason=str(error))
                    resolver = NoCredentialStore(str(error))

        source = upstreams
        if source is None:
            source = DbUpstreamSource(database.session) if database else StaticUpstreamSource([])

        version = routing_version or (
            RedisRoutingVersion(redis_client) if redis_client is not None else None
        )
        policy_source = policies
        if policy_source is None:
            if database is not None:
                policy_source = DbPolicySource(
                    database.session,
                    provider.policy(),
                    accept_mock_tests=not deployed,
                    version=version,
                    refresh_seconds=provider.gateway_upstream_refresh_seconds,
                    check_seconds=provider.gateway_routing_check_seconds,
                )
            else:
                policy_source = StaticPolicySource(provider.policy())

        pipeline = access
        if pipeline is None:
            pipeline = default_pipeline(settings, database)
        # The design gateway shares these checks (and their caches), not the AI quota step.
        design_access = pipeline

        # Quotas: on whenever there is somewhere to read them from (always when deployed).
        quota_source = quotas
        if quota_source is None and database is not None:
            quota_source = DbQuotaSource(
                database.session, ttl_seconds=quota_settings.quota_cache_seconds
            )
        price_source = prices or (
            DbPriceSource(database.session, ttl_seconds=metering.metering_price_cache_seconds)
            if database is not None
            else StaticPriceSource()
        )
        if isinstance(price_source, DbPriceSource):
            stack.push_async_callback(price_source.close)
            with anyio.move_on_after(5):  # the defaults serve until the first load lands
                await price_source.refresh()
        settler = None
        hooks = None
        if quota_source is not None:
            counters = quota_store or (
                RedisQuotaStore(redis_client) if redis_client is not None else MemoryQuotaStore()
            )
            pipeline = pipeline.with_step(
                QuotaStep(
                    quota_source,
                    counters,
                    fail_open=not deployed,
                    settings=quota_settings,
                    prices=price_source,
                )
            )
            settler = QuotaSettler(quota_source, counters)
            hooks = QuotaHooks(counters, price_source, quota_settings)
        writer = None
        if database is not None:
            writer = BufferedUsageWriter(
                database.session,
                flush_seconds=metering.metering_flush_seconds,
                batch_size=metering.metering_batch_size,
                max_buffer=metering.metering_max_buffer,
            )
            await writer.start()
            stack.push_async_callback(writer.stop)  # flush what is left before the database
        sink = MeteringSink(
            prices=price_source,
            downstream=usage or LogUsageSink(),
            settler=settler,
            writer=writer,
        )

        # Close early, extend and suspensions reach every replica at once (E06.S4).
        listener = None
        if redis_client is not None:
            listener = AccessCacheListener.for_pipeline(redis_client, pipeline)
            await listener.start()
            stack.push_async_callback(listener.stop)
        app.state.access_listener = listener

        app.state.database = database
        app.state.redis = redis_client
        app.state.usage_writer = writer
        live_pool = LivePool(
            source,
            AdapterContext(client=client, credentials=resolver),
            store,
            refresh_seconds=provider.gateway_upstream_refresh_seconds,
            cooldown_seconds=provider.gateway_upstream_cooldown_seconds,
            max_attempts=provider.gateway_max_upstream_attempts,
            require_https=deployed,
            version=version,
            check_seconds=provider.gateway_routing_check_seconds,
            anthropic_hosts=provider.anthropic_hosts(),
        )
        prober = HealthProber(live_pool, interval_seconds=provider.gateway_health_probe_seconds)
        prober.start()
        stack.push_async_callback(prober.stop)
        # Never stops the AI gateway: a design configuration error disables design only.
        await stack.enter_async_context(
            design_wiring.running(
                app,
                settings=settings,
                access=design_access,
                database=database,
                redis=redis_client,
                trust_env=provider.gateway_upstream_trust_env,
                overrides=design,
            )
        )
        app.state.proxy = ProxyService(
            access=pipeline,
            upstreams=live_pool,
            policies=policy_source,
            usage=sink,
            max_request_bytes=proxy.gateway_max_request_bytes,
            dispatch_rounds=proxy.gateway_dispatch_rounds,
            quota_hooks=hooks,
            lease_renew_seconds=quota_settings.quota_lease_renew_seconds,
        )
        log.info(
            "gateway.start",
            environment=settings.environment.value,
            version=__version__,
            database="configured" if database else "not_configured",
            redis="configured" if redis_client is not None else "not_configured",
            access_steps=pipeline.step_names,
            usage_records="database" if writer is not None else "log only",
        )

    app = FastAPI(
        title="PathCreators AI gateway",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    install_observability(app, settings, component="gateway")  # metrics port, Sentry
    app.state.gateway_middlewares = install_gateway_middlewares(app)  # features' own (above)
    app.add_middleware(RequestContextMiddleware)
    install_sentry_scrubber()
    declare(ROUTES)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(request: Request) -> JSONResponse:
        redis_state = "not_configured"
        client: Redis | None = request.app.state.redis
        if client is not None:
            try:
                await client.ping()
                redis_state = "ok"
            except (RedisError, OSError):
                redis_state = "unavailable"  # degraded, still serving (health falls back)
        return JSONResponse({"status": "ok", "redis": redis_state})

    async def messages(request: Request) -> Response:
        service: ProxyService = request.app.state.proxy
        return await service.handle(request, "/v1/messages")

    async def count_tokens(request: Request) -> Response:
        service: ProxyService = request.app.state.proxy
        return await service.handle(request, "/v1/messages/count_tokens")

    app.add_api_route("/v1/messages", messages, methods=["POST"])
    app.add_api_route("/v1/messages/count_tokens", count_tokens, methods=["POST"])
    design_wiring.install_routes(app)

    @app.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def not_served(rest: str) -> JSONResponse:
        path = "/" + rest
        shown = path if len(path) <= 80 and path.isascii() else "this path"
        return GatewayError(
            404, "not_found", GATEWAY_MESSAGES["not_found"].format(path=shown)
        ).response()

    return app


class _NoWindows:
    async def window(self, event_id: Any) -> None:
        return None
