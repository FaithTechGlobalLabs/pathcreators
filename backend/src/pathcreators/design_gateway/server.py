"""The design gateway's MCP endpoint (DES-02): the official MCP SDK, Streamable HTTP.

Claude Code connects to ``<gateway>/design/mcp`` with the builder token (``creator setup``
registers it with a ``headersHelper`` that prints the token, so it isn't stored in Claude
Code's config). Every HTTP request runs the shared access checks first:

* no token, or one that isn't valid: **401** before the MCP layer, so an unknown caller
  can't even list the tools;
* a valid token that isn't allowed right now (window closed, suspended, team not
  approved...): the MCP session still works, and each tool call answers with the reason as
  a tool error, which Claude Code shows the builder (DES-03 "each failed check returns a
  clear message, shown in Claude Code"). An HTTP error would only show as "failed to
  connect".

The server is **stateless** (``stateless=True``, JSON responses): any gateway replica answers
any request, and nothing about a conversation is kept between requests.

Tools: ``search_screens`` and ``search_flows`` (Mobbin, through ``service.DesignGateway``),
plus any registered through ``extensions.py`` (``<feature>/gateway_mcp.py``), behind the same
access checks.
Results come back as text (title, app, image link) plus the first images, so Claude can see
them. ``GET /design/status`` answers how many searches the team has left (``creator
doctor``), spending nothing.
"""

from __future__ import annotations

import base64
from typing import Any

import structlog
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from pathcreators import __version__
from pathcreators.design_gateway.extensions import ToolProvider, tool_table
from pathcreators.design_gateway.messages import access_message
from pathcreators.design_gateway.service import DesignGateway, DesignRefusal, SearchAnswer
from pathcreators.gateway.access.pipeline import AccessDenied, AccessGrant, DenialKind
from pathcreators.integrations.mobbin import Kind

log = structlog.get_logger(__name__)

SERVER_NAME = "pathcreators"
MCP_PATH = "/design/mcp"
STATUS_PATH = "/design/status"
GRANT = "pathcreators.design_grant"
DENIAL = "pathcreators.design_denial"
"""Keys in the request's own ASGI scope, never ``scope["state"]``: a server may share that dict
between requests (uvicorn copies it per request; a test harness's lifespan state doesn't), and
one request's access result must never answer another's (F-19)."""

INSTRUCTIONS = (
    "Design inspiration from Mobbin, through FaithTech's PathCreators design gateway. Use "
    "search_screens for single screens (a checkout page, a sign-up form) and search_flows for "
    "multi-step journeys (onboarding, donating). Each search uses one of the team's design "
    "searches for the event, so make each one count. Results are for inspiration: describe "
    "and adapt the ideas, never copy Mobbin's images into the team's app."
)

QUERY_SCHEMA: dict[str, Any] = {
    "type": "string",
    "minLength": 2,
    "maxLength": 200,
    "description": "What to look for, in a few words: 'checkout', 'donation receipt', "
    "'onboarding for a charity app'.",
}


DEFAULT_LIMITS = {"screen": 6, "flow": 4}


def tool_definitions(max_results: int) -> list[types.Tool]:
    def schema(default_limit: int) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": QUERY_SCHEMA,
                "platform": {
                    "type": "string",
                    "enum": ["web", "ios"],
                    "default": "web",
                    "description": "web (default) or ios.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": max_results,
                    "default": default_limit,
                    "description": f"How many results (1 to {max_results}).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        }

    readonly = types.ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=False)
    return [
        types.Tool(
            name="search_screens",
            title="Search Mobbin screens",
            description="Find real app screens on Mobbin for design inspiration (for example "
            "'checkout', 'empty state', 'settings'). Returns titles, apps, image links and "
            "the first images. Uses one of your team's design searches.",
            inputSchema=schema(min(DEFAULT_LIMITS["screen"], max_results)),
            annotations=readonly,
        ),
        types.Tool(
            name="search_flows",
            title="Search Mobbin flows",
            description="Find multi-step user flows on Mobbin (for example 'onboarding', "
            "'donation', 'sign up'). Returns each flow's title, app, number of screens and a "
            "preview image. Uses one of your team's design searches.",
            inputSchema=schema(min(DEFAULT_LIMITS["flow"], max_results)),
            annotations=readonly,
        ),
    ]


def render(answer: SearchAnswer, query: str) -> list[types.ContentBlock]:
    """Text first (every result, with its image link), then the images Claude can see."""
    noun = "screens" if answer.kind == "screen" else "flows"
    lines = [
        f'Mobbin {noun} for "{query}" ({answer.platform}, {len(answer.results)} results). '
        "For inspiration only: describe and adapt the ideas; don't copy these images into the "
        "app."
    ]
    if not answer.results:
        lines.append("Nothing matched. Try fewer or more general words.")
    for i, r in enumerate(answer.results, start=1):
        extra = f", {r.screens} screens" if r.screens else ""
        shown = " (image below)" if r.id in answer.images else ""
        line = f"{i}. {r.title or 'Untitled'} — {r.app or 'unknown app'}{extra}{shown}"
        if r.image_url:
            line += f"\n   Image: {r.image_url}"
        if r.link:
            line += f"\n   On Mobbin: {r.link}"
        lines.append(line)
    if answer.limit > 0:
        left = max(0, answer.limit - answer.used)
        lines.append(f"Design searches left for your team: {left} of {answer.limit}.")
    blocks: list[types.ContentBlock] = [types.TextContent(type="text", text="\n".join(lines))]
    for r in answer.results:
        image = answer.images.get(r.id)
        if image is not None:
            blocks.append(
                types.ImageContent(
                    type="image",
                    data=base64.b64encode(image.data).decode(),
                    mimeType=image.mime_type,
                )
            )
    return blocks


def _error(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=True)


def build_server(
    gateway: DesignGateway, providers: list[ToolProvider] | None = None
) -> Server[Any, Request]:
    design_tools = tool_definitions(gateway.settings.design_max_results)
    extra = tool_table(design_tools, providers or [])
    kept = list(dict.fromkeys(extra.values()))
    tools = [*design_tools, *(t for p in kept for t in p.tools())]
    instructions = " ".join([INSTRUCTIONS, *(p.instructions for p in kept)])
    server: Server[Any, Request] = Server(
        SERVER_NAME, version=__version__, instructions=instructions
    )

    @server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_tools() -> list[types.Tool]:
        return tools

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        if name not in ("search_screens", "search_flows") and name not in extra:
            return _error(f"PathCreators: there is no tool called {name[:40]!r}.")
        request = server.request_context.request
        scope = request.scope if request is not None else {}
        denial: AccessDenied | None = scope.get(DENIAL)
        grant: AccessGrant | None = scope.get(GRANT)
        if denial is not None or grant is None:
            if denial is None:
                return _error("PathCreators: not signed in.")
            # Other features' tools: the AI gateway's own words (they aren't design inspiration).
            return _error(denial.message if name in extra else access_message(denial))
        if name in extra:
            return await extra[name].call(name, arguments, grant)
        kind: Kind = "screen" if name == "search_screens" else "flow"
        query = str(arguments.get("query", ""))
        default = DEFAULT_LIMITS[kind]
        try:
            answer = await gateway.search(
                grant,
                kind,
                query,
                platform=arguments.get("platform", "web"),
                limit=int(arguments.get("limit", default)),
            )
        except DesignRefusal as refusal:
            return _error(refusal.message)
        return types.CallToolResult(content=render(answer, " ".join(query.split())[:200]))

    return server


def _bearer(scope: Scope) -> str | None:
    headers: dict[str, str] = {
        k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]
    }
    scheme, _, value = headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return headers.get("x-api-key", "").strip() or None


def _unauthorized(denial: AccessDenied) -> JSONResponse:
    return JSONResponse(
        {
            "type": "error",
            "error": {
                "type": "authentication_error",
                "message": access_message(denial),
                "pathcreators_code": denial.code,
            },
        },
        status_code=401,
        headers={"WWW-Authenticate": 'Bearer realm="pathcreators"', "Cache-Control": "no-store"},
    )


class DesignMCPEndpoint:
    """The ASGI app at ``/design/mcp``: access checks, then the SDK's session manager."""

    def __init__(self, gateway: DesignGateway, providers: list[ToolProvider] | None = None) -> None:
        self.gateway = gateway
        self.server = build_server(gateway, providers)
        # Bearer tokens, no cookies: a DNS-rebinding page gets nothing it can use, and the
        # gateway's own host names (behind the load balancer) vary per environment.
        self.manager = StreamableHTTPSessionManager(
            app=self.server,
            json_response=True,
            stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope[GRANT] = scope[DENIAL] = None  # this request's own answer only
        try:
            scope[GRANT] = await self.gateway.authorize(_bearer(scope))
        except AccessDenied as denial:
            if denial.kind is DenialKind.AUTH:
                await _unauthorized(denial)(scope, receive, send)
                return
            scope[DENIAL] = denial  # the session works; each tool call says why not
        await self.manager.handle_request(scope, receive, send)


async def status_endpoint(request: Request) -> JSONResponse:
    """``GET /design/status``: the access checks and the team's design searches left."""
    gateway: DesignGateway = request.app.state.design_gateway
    try:
        grant = await gateway.authorize(_bearer(request.scope))
    except AccessDenied as denial:
        if denial.kind is DenialKind.AUTH:
            return _unauthorized(denial)
        return JSONResponse(
            {
                "type": "error",
                "error": {
                    "type": "rate_limit_error",
                    "message": access_message(denial),
                    "pathcreators_code": denial.code,
                },
            },
            status_code=429,
            headers={"x-should-retry": "false", "Cache-Control": "no-store"},
        )
    try:
        status = await gateway.status(grant)
    except DesignRefusal as refusal:
        disabled = refusal.code == "design_disabled"
        return JSONResponse(
            {
                "type": "error",
                "error": {
                    "type": "api_error" if disabled else "rate_limit_error",
                    "message": refusal.message,
                    "pathcreators_code": refusal.code,
                },
            },
            status_code=503 if disabled else 429,
            headers={"x-should-retry": "false", "Cache-Control": "no-store"},
        )
    return JSONResponse(
        {
            "status": "ok",
            "searches_used": status.used,
            "searches_limit": status.limit,
            "searches_left": status.left,
            "mobbin": status.mobbin,
        },
        headers={"Cache-Control": "no-store"},
    )
