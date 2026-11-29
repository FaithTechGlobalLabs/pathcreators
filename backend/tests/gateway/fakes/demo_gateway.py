"""The real gateway app, wired to test doubles, as a process: for the Claude Code CLI test and
the local demo.

Everything is the production code path (``pathcreators.gateway.app.create_app``) except three
injected collaborators that other stories own or that need real accounts:

* access: ``StubAccess`` with one builder whose token is read from ``--token-file``
  (E06.S1.T1 brings real builder tokens, E05.S4.T1 team approval);
* upstreams: one ``anthropic_api`` upstream at ``--upstream-url`` (the fake Anthropic API);
* credentials: the pool key read from ``--key-file`` (production opens it from the encrypted
  store; ``tests/db/test_gateway_db.py`` covers that path).

    python -m tests.gateway.fakes.demo_gateway --port 59210 \\
        --upstream-url http://127.0.0.1:59211 --key-file KEY --token-file TOKEN
"""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path

import uvicorn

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
    parser.add_argument("--token-file", type=Path, required=True)
    args = parser.parse_args()

    stub = StubAccess.with_one_builder(args.token_file.read_text().strip())
    credential_id = uuid.uuid4()
    upstream = UpstreamSpec(
        name="anthropic-key-1",
        type=UpstreamType.ANTHROPIC_API,
        base_url=args.upstream_url,
        credential_id=credential_id,
    )
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource([upstream]),
        credentials=StaticCredentialResolver({credential_id: args.key_file.read_text().strip()}),
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
