"""The real gateway app as a process, with the design gateway, for the Claude Code demo
(``test_claude_code_design.py``) and for trying it by hand.

Production code path (``create_app``; the Mobbin client comes from ``make_client``, so with
``PATHCREATORS_MOBBIN_MODE=real`` and a ``mobbin_api_key`` secret it is the real REST client)
with test doubles for what needs accounts or a database: ``StubAccess`` (one open event,
one team per builder token) and the design quotas in memory.

    python -m tests.design_gateway.demo_gateway --port 59980 --upstream-url URL \\
        --key-file POOL_KEY --tokens-file TOKENS.json --design-quota 1

``TOKENS.json`` maps a name to the builder token generated for it; each gets its own team.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

import uvicorn

from pathcreators.design_gateway.service import StaticDesignQuotas
from pathcreators.design_gateway.wiring import DesignOverrides
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--upstream-url", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--tokens-file", type=Path, required=True)
    parser.add_argument("--design-quota", type=int, default=20)
    args = parser.parse_args()

    stub = StubAccess()
    event = stub.add_event("Build Night Beirut")
    for token in json.loads(args.tokens_file.read_text()).values():
        stub.add_builder(token, team_id=stub.add_team(), event_id=event)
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
        design=DesignOverrides(quotas=StaticDesignQuotas({event: args.design_quota})),
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
