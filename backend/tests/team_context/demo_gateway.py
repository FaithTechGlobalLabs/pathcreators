"""The real gateway app as a process, with the PathCreators team tools, for the Claude Code demo
(``test_claude_code_team_context.py``).

Production code path (``create_app``, the hosted MCP server, its tool hook, the team tools and
their text) with test doubles for what needs accounts or a database: ``StubAccess`` (one open
event, one team per builder token) and each team's environment read from ``WORLD.json`` (what
``TeamContext`` would read from Postgres and the latest reading), prepared by the test from
real output.

    python -m tests.team_context.demo_gateway --port P --upstream-url URL \\
        --key-file POOL_KEY --tokens-file TOKENS.json --world-file WORLD.json
"""

from __future__ import annotations

import argparse
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn

from pathcreators.deployments.schemas import TeamDeploymentsOut
from pathcreators.design_gateway.extensions import ToolHost
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.team_context import gateway_mcp
from pathcreators.team_context.profile import TeamProfile
from pathcreators.team_context.service import DeployStatusOut, LogsOut
from pathcreators.team_context.snapshots import TeamSnapshot


class WorldContext:
    """``TeamContext``'s answers, per team, from the prepared world."""

    def __init__(self, world: dict[uuid.UUID, dict[str, Any]]) -> None:
        self.world = world

    async def profile(self, team: uuid.UUID) -> TeamProfile | None:
        return TeamProfile.model_validate(self.world[team]["profile"])

    async def deploys(self, team: uuid.UUID, who: Any) -> TeamDeploymentsOut:
        return TeamDeploymentsOut.model_validate(self.world[team]["status"])

    async def snapshot(self, team: uuid.UUID) -> TeamSnapshot | None:
        return None

    async def deploy_status(self, team: uuid.UUID, who: Any, snap: Any = None) -> DeployStatusOut:
        return DeployStatusOut.model_validate(self.world[team]["status"])

    async def logs(self, team: uuid.UUID, snap: Any = None) -> LogsOut:
        return LogsOut.model_validate(self.world[team]["logs"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--upstream-url", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--tokens-file", type=Path, required=True)
    parser.add_argument("--world-file", type=Path, required=True)
    args = parser.parse_args()

    stub = StubAccess()
    event = stub.add_event("Build Night Beirut")
    world_by_name = json.loads(args.world_file.read_text())
    world: dict[uuid.UUID, dict[str, Any]] = {}
    for name, token in json.loads(args.tokens_file.read_text()).items():
        team = stub.add_team()
        stub.add_builder(token, team_id=team, event_id=event)
        world[team] = world_by_name[name]

    @asynccontextmanager
    async def open_tools(host: ToolHost) -> AsyncIterator[gateway_mcp.TeamContextTools]:
        yield gateway_mcp.TeamContextTools(WorldContext(world))  # type: ignore[arg-type]

    gateway_mcp.open_tools = open_tools
    credential_id = uuid.uuid4()
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource(
            [
                UpstreamSpec(
                    name="anthropic-key-1",
                    type=UpstreamType.ANTHROPIC_API,
                    base_url=args.upstream_url,
                    credential_id=credential_id,
                )
            ]
        ),
        credentials=StaticCredentialResolver({credential_id: args.key_file.read_text().strip()}),
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
