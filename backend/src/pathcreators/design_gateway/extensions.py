"""More tools on the hosted PathCreators MCP server (``/design/mcp``): the registration hook.

Claude Code already reaches this server with the builder token (``creator setup``'s
``headersHelper``), and every request already passes the AI gateway's access checks (token,
builder, team approved, event window, suspension, close cut-off). A feature that wants to give
Claude more tools adds them here instead of standing up a second server, with one private
file, nothing central edited (the same style as ``<feature>/gateway_middleware.py``):

``<feature>/gateway_mcp.py``::

    def open_tools(host: ToolHost) -> AbstractAsyncContextManager[ToolProvider]: ...

``open_tools`` is entered in the gateway's lifespan (collaborators from ``host``) and closed at
shutdown. Its provider lists tools and answers calls; a call only reaches it with an
``AccessGrant`` (a refused token never gets there), and must act for ``grant.team_id`` alone.

* A module that fails to import or lacks ``open_tools``, a provider whose ``open_tools`` raises,
  and a provider that reuses a tool name are left out and logged at error level: their tools
  are missing, the AI and design gateways keep serving (as a design error never takes AI down).

Today: ``team_context/gateway_mcp.py`` (E10.S2: ``team_profile``, ``app_url``,
``deploy_status``, ``app_logs``).
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Protocol

import structlog
from mcp import types
from redis.asyncio import Redis

from pathcreators.db.session import Database
from pathcreators.discovery import walk_modules
from pathcreators.gateway.access.pipeline import AccessGrant
from pathcreators.settings import Settings

log = structlog.get_logger(__name__)

MODULE = "gateway_mcp"


@dataclass(frozen=True)
class ToolHost:
    """What the gateway lends a tool module."""

    settings: Settings
    database: Database | None
    redis: Redis | None


class ToolProvider(Protocol):
    instructions: str
    """A sentence or two added to the server's instructions for Claude."""

    def tools(self) -> list[types.Tool]: ...

    async def call(
        self, name: str, arguments: dict[str, Any], grant: AccessGrant
    ) -> types.CallToolResult: ...


def load_tool_modules() -> list[ModuleType]:
    """Every ``<feature>/gateway_mcp.py`` under ``pathcreators``, by module name."""
    import pathcreators

    found: list[ModuleType] = []
    for name in walk_modules(pathcreators):
        if name.split(".")[-1] != MODULE:
            continue
        try:
            module = import_module(name)
        except Exception as exc:  # its tools are missing; the gateway keeps serving
            _left_out(name, f"{type(exc).__name__}: {str(exc)[:200]}")
            continue
        if not callable(getattr(module, "open_tools", None)):
            _left_out(name, "it must define open_tools(host)")
            continue
        found.append(module)
    return sorted(found, key=lambda m: m.__name__)


def _left_out(module: str, error: str) -> None:
    log.error("design_gateway.tools_unavailable", module=module, error=error)


async def open_providers(stack: AsyncExitStack, host: ToolHost) -> list[ToolProvider]:
    """Enter every tool module's ``open_tools`` on ``stack``."""
    providers: list[ToolProvider] = []
    for module in load_tool_modules():
        try:
            provider: ToolProvider = await stack.enter_async_context(module.open_tools(host))
        except Exception as exc:  # its tools are missing; the gateway keeps serving
            _left_out(module.__name__, f"{type(exc).__name__}: {str(exc)[:200]}")
            continue
        providers.append(provider)
    return providers


def tool_table(builtin: list[types.Tool], providers: list[ToolProvider]) -> dict[str, ToolProvider]:
    """Which provider answers which tool name. A provider that reuses a name is left out."""
    seen = {t.name for t in builtin}
    table: dict[str, ToolProvider] = {}
    for provider in providers:
        names = [t.name for t in provider.tools()]
        clash = sorted(set(names) & seen) or sorted({n for n in names if names.count(n) > 1})
        if clash:
            _left_out(type(provider).__name__, f"it reuses the tool name {clash[0]!r}")
            continue
        seen.update(names)
        table.update(dict.fromkeys(names, provider))
    return table
