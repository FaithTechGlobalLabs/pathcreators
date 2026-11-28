"""Minimal design-gateway spike: MCP server (Streamable HTTP) on 127.0.0.1:58701."""
import logging
import os

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from mobbin_client import (AuthRejected, MobbinClient, MobbinError, NotConfigured, RateLimited,
                           as_dicts, make_client)

PORT = int(os.environ.get("SPIKE_PORT", "58701"))
log = logging.getLogger("design-gateway-spike")


def user_message(e: MobbinError) -> str:
    """Builder-facing text. Never includes the credential or the upstream response body."""
    if isinstance(e, RateLimited):
        wait = f"in {e.retry_after} s" if e.retry_after is not None else "in about a minute"
        return (f"Mobbin rate limit reached (shared by all teams). Try again {wait}."
                + (f" retry_after_seconds={e.retry_after}" if e.retry_after is not None else ""))
    if isinstance(e, AuthRejected):
        why = ("the organisation API key is invalid or revoked" if e.status == 401
               else "the organisation's Mobbin plan does not allow API access")
        return f"Mobbin rejected the design gateway's credential (HTTP {e.status}: {why}). Tell the event admins."
    if isinstance(e, NotConfigured):
        return str(e)
    return f"{e}. Try again shortly; tell the event admins if it persists."


def build_server(client: MobbinClient | None = None) -> FastMCP:
    """`client=None` resolves the backend lazily on first call, so the server starts without a key."""
    mcp = FastMCP("design-gateway-spike", host="127.0.0.1", port=PORT)
    state: dict[str, MobbinClient | None] = {"backend": client}

    @mcp.tool()
    async def search_inspiration(query: str) -> dict:
        """Search Mobbin for UI inspiration screens."""
        try:
            if state["backend"] is None:
                state["backend"] = make_client()  # NotConfigured until the key exists
            screens = await state["backend"].search(query)
        except MobbinError as e:
            log.warning("mobbin call failed: %s", type(e).__name__)
            raise ToolError(user_message(e)) from None
        except Exception as e:  # never leak details/credential
            log.warning("mobbin call failed: %s", type(e).__name__)
            raise ToolError("Mobbin request failed. Tell the event admins if it persists.") from None
        return {"query": query, "results": as_dicts(screens)}

    return mcp


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build_server().run(transport="streamable-http")
