"""Team-page inspiration search through the design gateway's service layer (DES-06).

``web_search_running`` builds the design gateway **in the API process** with the design
gateway's own wiring (``design_wiring.running``): the same Mobbin client choice (the real API
with ``mobbin_api_key``, the fake only locally, "not set up" in staging and production without
a key), the same limiter, the same metering into ``design_usage`` and the same log filter for
image URLs. Only the access pipeline differs (``access.py``). Nothing here calls Mobbin or
counts anything itself.

The team page and Claude Code share one design quota and one workspace limit **across
processes only when Redis is configured** (``redis_url``, required in staging and production):
then both use the same ``RedisDesignLimiter``, and the gateway's ``AccessCacheListener`` makes
a suspension, a restore or a close apply on the page at once. Without Redis (local only) each
process keeps its own in-memory counters, seeded from the metered totals in the database.

Starting the API never fails because of this feature: a bad switch value, bad device-auth
settings or an unusable Redis URL is logged at error level and the section says "off" or "not
set up".

What the team page gets differs from the MCP tools in one way: **images are never fetched
by PathCreators** for the web. The browser loads them straight from Mobbin's own hosts
(``mobbin_image_hosts``; any other URL is dropped), so no image passes through or is held by
the server, and each result credits Mobbin with its link there.

Nothing is cached or stored (DES-07): results live in the response only, which is sent with
``Cache-Control: no-store``; the query is never logged.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Literal

import structlog
from fastapi import FastAPI
from pydantic import BaseModel, StringConstraints
from redis.asyncio import Redis

from pathcreators.db.session import Database
from pathcreators.design_gateway import wiring as design_wiring
from pathcreators.design_gateway.messages import LIMIT_MESSAGES
from pathcreators.design_gateway.service import DesignGateway, DesignRefusal
from pathcreators.gateway.access.invalidation import AccessCacheListener
from pathcreators.gateway.access.pipeline import AccessDenied, AccessGrant
from pathcreators.inspiration.access import member_pass, member_pipeline
from pathcreators.inspiration.settings import InspirationSettings
from pathcreators.integrations.mobbin import DesignResult, Kind, MobbinSettings, Platform
from pathcreators.integrations.mobbin.client import host_allowed
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)

STATE_KEY = "inspiration_search"
UNAVAILABLE_KEY = "inspiration_unavailable"
REDIS_TIMEOUT_SECONDS = 2.0

# --- what the team page reads ----------------------------------------------------------------

State = Literal["ready", "quota_reached", "off", "not_set_up", "unavailable"]


class InspirationStatusOut(BaseModel):
    """Whether the team can search from the team page now, and how many searches are left."""

    team_id: uuid.UUID
    state: State
    """``ready``; ``quota_reached`` (the team's design quota is used up); ``off`` (the licence
    switch is off, D-02); ``not_set_up`` (no Mobbin account on the gateway); ``unavailable``
    (the access rules say not now: window, approval, suspension; ``message`` says why)."""
    message: str | None = None
    searches_used: int | None = None
    searches_limit: int | None = None
    searches_left: int | None = None


class InspirationSearchIn(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    """Stripped first: a query of spaces is refused (422) and spends nothing."""
    kind: Kind = "screen"
    """``screen`` (single screens) or ``flow`` (multi-step journeys)."""
    platform: Literal["web", "ios"] = "web"


class InspirationResultOut(BaseModel):
    id: str
    title: str
    app: str
    platform: str
    image_url: str | None
    """On one of Mobbin's own hosts, for the browser to load directly; ``None`` otherwise."""
    link: str | None
    """The result's page on Mobbin (https, Mobbin's hosts only), when Mobbin gives one."""
    screens: int | None = None


class InspirationResultsOut(BaseModel):
    team_id: uuid.UUID
    query: str
    kind: Kind
    platform: str
    results: list[InspirationResultOut]
    searches_used: int
    searches_limit: int
    searches_left: int


# --- refusals, in team-page words ------------------------------------------------------------

ACCESS_MESSAGES = {
    "builder_not_on_team": "You're no longer on this team, so you can't search for design "
    "inspiration here.",
    "builder_suspended": "Your access is paused by the event team. Please talk to an organiser "
    "at the help desk.",
    "team_not_approved": "Design inspiration opens once your team is approved for the event.",
    "team_rejected": "Your team wasn't approved for this event, so design inspiration is off.",
    "team_withdrawn": "Your team was withdrawn from this event, so design inspiration is off.",
    "team_suspended": "Your team's access is paused by the event team. Please talk to an "
    "organiser at the help desk.",
    "event_closed": "Event closed. The build window has ended, so design inspiration is off.",
    "event_unknown": "We can't find this team's event. Tell an organiser.",
}
NOT_SIGNED_IN = "Sign in to PathCreators to continue."
OFF_MESSAGE = (
    "Searching Mobbin from the team page isn't switched on yet: FaithTech is still confirming "
    "with Mobbin that everyone on a team may see its results. Builders can search from Claude "
    "Code, and you can sketch ideas together on your team board."
)
NOT_SET_UP_MESSAGE = (
    "Design inspiration isn't set up for this event yet (PathCreators has no Mobbin account "
    "connected). Tell an organiser."
)
QUOTA_CODES = frozenset({"design_quota", "design_quota_none"})
NOT_SET_UP_CODES = frozenset({"upstream_not_configured", "design_disabled"})


def _web(text: str) -> str:
    """The gateway's message without the "PathCreators:" lead (the page already is)."""
    for lead in ("PathCreators design inspiration: ", "PathCreators: "):
        if text.startswith(lead):
            text = text.removeprefix(lead)
            return text[:1].upper() + text[1:]
    return text


def access_text(denial: AccessDenied) -> str:
    if denial.code in ("no_token", "bad_token", "signed_out_at_close"):
        return NOT_SIGNED_IN
    return ACCESS_MESSAGES.get(denial.code) or _web(denial.message)


class Refused(Exception):  # noqa: N818 - a refusal shown on the team page, not a bug
    def __init__(
        self, status: int, code: str, message: str, retry_after: int | None = None
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def _refused(refusal: DesignRefusal) -> Refused:
    code = refusal.code
    if code in QUOTA_CODES or code in ("design_team_rate", "design_org_rate", "design_paused"):
        status = 429
    elif code in NOT_SET_UP_CODES:
        status = 503
    elif code in ("upstream_rate",):
        status = 429
    elif code in ("upstream_auth", "upstream_error"):
        status = 502
    else:  # design_unavailable, design_not_ready
        status = 503
    message = NOT_SET_UP_MESSAGE if code in NOT_SET_UP_CODES else _web(refusal.message)
    return Refused(status, code, message, refusal.retry_after)


# --- the search ------------------------------------------------------------------------------


class WebSearch:
    """The design gateway as the team page uses it."""

    def __init__(self, gateway: DesignGateway, mobbin: MobbinSettings) -> None:
        self.gateway = gateway
        self._image_hosts = list(mobbin.mobbin_image_hosts)
        self._api_url = mobbin.mobbin_api_url

    @property
    def not_set_up(self) -> bool:
        return self.gateway.mobbin_mode in ("not_configured", "disabled")

    async def _grant(
        self, session_id: uuid.UUID, user_id: uuid.UUID, team_id: uuid.UUID
    ) -> AccessGrant:
        return await self.gateway.authorize(member_pass(session_id, user_id, team_id))

    async def status(
        self, session_id: uuid.UUID, user_id: uuid.UUID, team_id: uuid.UUID
    ) -> InspirationStatusOut:
        """What the section shows before a search. Spends nothing."""
        if self.not_set_up:
            return InspirationStatusOut(
                team_id=team_id, state="not_set_up", message=NOT_SET_UP_MESSAGE
            )
        try:
            grant = await self._grant(session_id, user_id, team_id)
        except AccessDenied as denial:
            return InspirationStatusOut(
                team_id=team_id, state="unavailable", message=access_text(denial)
            )
        try:
            status = await self.gateway.status(grant)
        except DesignRefusal as refusal:
            refused = _refused(refusal)
            state: State = "not_set_up" if refusal.code in NOT_SET_UP_CODES else "unavailable"
            return InspirationStatusOut(team_id=team_id, state=state, message=refused.message)
        counts = {
            "searches_used": status.used,
            "searches_limit": status.limit,
            "searches_left": status.left,
        }
        if status.left <= 0:
            key = "design_quota" if status.limit > 0 else "design_quota_none"
            message = _web(LIMIT_MESSAGES[key].format(limit=status.limit))
            return InspirationStatusOut(
                team_id=team_id, state="quota_reached", message=message, **counts
            )
        return InspirationStatusOut(team_id=team_id, state="ready", **counts)

    async def search(
        self,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        team_id: uuid.UUID,
        request: InspirationSearchIn,
    ) -> InspirationResultsOut:
        """One search, counted against the team's design quota. Raises ``Refused``."""
        if self.not_set_up:
            raise Refused(503, "upstream_not_configured", NOT_SET_UP_MESSAGE)
        try:
            grant = await self._grant(session_id, user_id, team_id)
        except AccessDenied as denial:
            raise Refused(403, denial.code, access_text(denial), denial.retry_after) from None
        platform: Platform = request.platform
        try:
            answer = await self.gateway.search(
                grant,
                request.kind,
                request.query,
                platform=platform,
                limit=self.gateway.settings.design_max_results,
            )
        except DesignRefusal as refusal:
            raise _refused(refusal) from None
        left = max(0, answer.limit - answer.used)
        return InspirationResultsOut(
            team_id=team_id,
            query=" ".join(request.query.split())[: self.gateway.settings.design_query_max_chars],
            kind=answer.kind,
            platform=answer.platform,
            results=[self._result(r) for r in answer.results],
            searches_used=answer.used,
            searches_limit=answer.limit,
            searches_left=left,
        )

    def _allowed(self, url: str | None) -> str | None:
        if not url:
            return None
        return url if host_allowed(url, self._image_hosts, self._api_url) else None

    def _result(self, r: DesignResult) -> InspirationResultOut:
        link = (
            r.link
            if r.link and host_allowed(r.link, self._image_hosts, "https://mobbin.com")
            else None
        )
        return InspirationResultOut(
            id=r.id,
            title=r.title,
            app=r.app,
            platform=r.platform,
            image_url=self._allowed(r.image_url),
            link=link,
            screens=r.screens,
        )


# --- the lifespan ----------------------------------------------------------------------------

_overrides: design_wiring.DesignOverrides | None = None


def use_design_overrides(overrides: design_wiring.DesignOverrides | None) -> None:
    """Tests and the local demo inject a Mobbin client or a shared limiter (``None`` resets)."""
    global _overrides
    _overrides = overrides


def web_search_of(app: FastAPI) -> WebSearch | None:
    """The running search, or ``None`` when it isn't running (``unavailable_state`` says why)."""
    search: WebSearch | None = getattr(app.state, STATE_KEY, None)
    return search


def unavailable_state(app: FastAPI) -> Literal["off", "not_set_up"]:
    """Why the search isn't running: the licence switch is off, or it couldn't be set up."""
    state: Literal["off", "not_set_up"] = getattr(app.state, UNAVAILABLE_KEY, "not_set_up")
    return state


def _switch_on(settings: Settings) -> bool:
    try:
        return get_settings(InspirationSettings).web_search_on(settings.environment)
    except Exception as error:  # a bad PATHCREATORS_INSPIRATION_WEB_SEARCH: off, loudly
        log.error("inspiration.web_search_misconfigured", error=type(error).__name__)
        return False


def _cache_seconds() -> float:
    try:
        return get_settings(DeviceAuthSettings).builder_token_cache_seconds
    except Exception as error:  # the device-auth settings' own owner reports them at start
        log.error("inspiration.cache_seconds_default", error=type(error).__name__)
        return 10.0


def _redis(settings: Settings) -> Redis | None:
    """A Redis client, or ``None`` without ``redis_url``. Raises ``ValueError`` for a URL that
    can't be used."""
    if settings.redis_url is None:
        return None
    return Redis.from_url(
        settings.redis_url.get_secret_value(),
        socket_timeout=REDIS_TIMEOUT_SECONDS,
        socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
    )


def _mobbin_settings() -> MobbinSettings:
    try:
        return get_settings(MobbinSettings)
    except Exception:  # a configuration error: the gateway is disabled and says so
        return MobbinSettings.model_construct()


@asynccontextmanager
async def web_search_running(app: FastAPI) -> AsyncIterator[None]:
    """Build the design gateway for the team page when the licence switch is on. Never stops
    the API from starting: anything that goes wrong here leaves the section "not set up"."""
    setattr(app.state, STATE_KEY, None)
    setattr(app.state, UNAVAILABLE_KEY, "not_set_up")
    settings = get_settings(Settings)
    if not _switch_on(settings):
        setattr(app.state, UNAVAILABLE_KEY, "off")
        log.info("inspiration.web_search", enabled=False, reason="licence switch off (D-02)")
        yield
        return
    database: Database | None = getattr(app.state, "database", None)
    if database is None:
        log.error("inspiration.web_search", enabled=False, reason="no database")
        yield
        return
    deployed = settings.environment in (Environment.STAGING, Environment.PRODUCTION)
    async with AsyncExitStack() as stack:
        search: WebSearch | None = None
        try:
            redis = _redis(settings)
            if redis is not None:
                stack.push_async_callback(redis.aclose)
            elif deployed:  # one quota across processes needs Redis: don't count alone
                raise RuntimeError(f"redis_url is required in {settings.environment.value}")
            pipeline = member_pipeline(database.session, ttl_seconds=_cache_seconds())
            gateway = await stack.enter_async_context(
                design_wiring.running(
                    app,
                    settings=settings,
                    access=pipeline,
                    database=database,
                    redis=redis,
                    overrides=_overrides,
                )
            )
            # The browser loads images from Mobbin's hosts itself: the server never fetches,
            # holds or relays one for the team page.
            gateway.settings = gateway.settings.model_copy(update={"design_images_per_search": 0})
            if redis is not None:  # suspensions, restores and closes apply at once
                listener = AccessCacheListener.for_pipeline(redis, pipeline)
                await listener.start()
                stack.push_async_callback(listener.stop)
            search = WebSearch(gateway, _mobbin_settings())
        except Exception as error:
            log.error(
                "inspiration.web_search",
                enabled=False,
                reason="could not be set up",
                error=type(error).__name__,
                detail=str(error)[:200],
            )
        if search is not None:
            setattr(app.state, STATE_KEY, search)
            log.info("inspiration.web_search", enabled=True, mobbin=search.gateway.mobbin_mode)
        try:
            yield
        finally:
            setattr(app.state, STATE_KEY, None)
