"""The real gateway app as a process, with one builder per situation the builder must be told
about (E06.S3.T4): quota reached, rate limited, suspended, event closed, not open yet, plus a
healthy one. For the real Claude Code CLI test (``test_claude_code_quota.py``).

Production code path (``create_app``) with test doubles for what needs accounts or a
database: ``StubAccess`` (builders, teams, windows), a ``StaticQuotaSource`` and the in-memory
quota store, one fake ``anthropic_api`` upstream and its key.

    python -m tests.gateway.fakes.quota_gateway --port 59490 --upstream-url URL \\
        --key-file KEY --tokens-file TOKENS.json

``TOKENS.json`` maps a situation to the builder token generated for it by the test.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn

from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.access.pipeline import TeamStatus, standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.quota.service import StaticQuotaSource
from pathcreators.gateway.quota.store import MemoryQuotaStore
from tests.gateway.quota_support import quota_state

SITUATIONS = ("ok", "quota", "spend_cap", "rate", "suspended", "closed", "not_open", "smoothed")


def build(tokens: dict[str, str]) -> tuple[StubAccess, StaticQuotaSource]:
    stub = StubAccess()
    now = datetime.now(UTC)
    open_event = stub.add_event("Build Night Beirut")
    closed_event = stub.add_event(
        "Build Night Beirut", opens_at=now - timedelta(hours=6), closes_at=now - timedelta(hours=1)
    )
    future_event = stub.add_event(
        "Build Night Beirut", opens_at=now + timedelta(days=2), closes_at=now + timedelta(days=3)
    )
    quotas = StaticQuotaSource()
    for situation, token in tokens.items():
        event = {"closed": closed_event, "not_open": future_event}.get(situation, open_event)
        team = uuid.uuid4()
        stub.teams[team] = TeamStatus(approved=True, suspended=situation == "suspended")
        stub.add_builder(token, team_id=team, event_id=event)
        limits: dict[str, object] = {"event_name": "Build Night Beirut"}
        if situation == "quota":
            limits["budget_usd"] = 0.0
        if situation == "spend_cap":
            limits["spend_cap_usd"] = 0
        if situation == "rate":
            limits.update(rate_per_minute=1, burst=1)
        if situation == "smoothed":
            limits.update(rate_per_minute=30, burst=1)  # one more every 2 s
        quotas.quotas[team] = quota_state(team, event, **limits)  # type: ignore[arg-type]
    return stub, quotas


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--upstream-url", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--tokens-file", type=Path, required=True)
    args = parser.parse_args()

    stub, quotas = build(json.loads(args.tokens_file.read_text()))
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
        quotas=quotas,
        quota_store=MemoryQuotaStore(),
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
