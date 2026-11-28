# E02.S2 Mobbin design-gateway spike

Run (fake backend, no credential). Dependencies come from the committed `uv.lock`:

    cd spikes/E02.S2 && uv sync --locked      # creates .venv with runtime + dev deps, exact versions
    .venv/bin/python server.py &              # 127.0.0.1:58701, Streamable HTTP at /mcp
    .venv/bin/python client_demo.py "onboarding screens"
    .venv/bin/python -m pytest -q

Real call: `MOBBIN_MODE=real` reads `mobbin_api_key` from the secrets dir (`$PC_SECRETS_DIR`, default
`<repo root>/.secrets/`): a Mobbin Workspace API key (Team/Enterprise plan). The server starts without
the key; the tool then returns a "not configured" error. `MOBBIN_API_URL` overrides the endpoint (tests
point it at a local stub).

Tool errors are MCP tool errors (`isError`) with distinct, builder-readable text: rate limit (with the
Retry-After seconds), credential rejected (401 invalid/revoked key, 403 plan without API access), not
configured, or a generic upstream failure. None of them carries the key or the upstream response body.

STATUS: the shared org account is approved by the owner (ADR-010, ADR-003). The live call is BLOCKED only
on the credential: a Team/Enterprise plan and a workspace API key cost money, so buying them is a human
decision. The real client is tested against a mock transport and a local failing stub only; the response
parsing is unverified against the live API.

Requires `mcp>=1.8,<2`: 1.8.0 added Streamable HTTP and `streamablehttp_client`. mcp 2.x renamed FastMCP to MCPServer.
