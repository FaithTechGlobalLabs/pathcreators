"""The design gateway (E10.S1, C-10, DES-01 … DES-07, NFR-13): Mobbin inspiration in Claude
Code through FaithTech's single organisation account (ADR-003, ADR-010).

* ``server.py``: the hosted MCP endpoint (official SDK, Streamable HTTP, stateless) at
  ``/design/mcp`` in the gateway process, and ``/design/status`` for ``creator doctor``.
* ``service.py``: the request path: shared access checks, design quota and licence limits,
  Mobbin, metering.
* ``limits.py``: the team's design quota and rate and the workspace-wide Mobbin limit, in
  Redis (atomic Lua).
* ``messages.py``: what the builder reads when a search is refused.
* ``wiring.py``: how ``gateway/app.py`` mounts it. ``settings.py``: the limits.
* ``extensions.py``: other features' tools on the same server (``<feature>/gateway_mcp.py``,
  E10.S2's team context).
* ``usage.py``: design usage for the console overview and the spend model.

Mobbin itself is ``integrations/mobbin``; usage counts are ``gateway/metering/design.py``.
"""
