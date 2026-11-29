"""Team quotas for gateway tests that use the access stub (E06.S3)."""

from __future__ import annotations

import uuid

from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.quota.service import StaticQuotaSource, TeamQuotaState
from pathcreators.gateway.quota.store import Usage

USD = 1_000_000


def quota_state(
    team_id: uuid.UUID,
    event_id: uuid.UUID,
    *,
    budget_usd: float = 40.0,
    spend_cap_usd: int = 50,
    token_limit: int = 2_000_000,
    request_limit: int = 2_000,
    rate_per_minute: int = 600,
    burst: int = 100,
    max_concurrent: int = 50,
    event_name: str = "Demo Build Night",
) -> TeamQuotaState:
    return TeamQuotaState(
        team_id=team_id,
        event_id=event_id,
        event_name=event_name,
        budget_micros=int(budget_usd * USD),
        spend_cap_micros=spend_cap_usd * USD,
        token_limit=token_limit,
        request_limit=request_limit,
        rate_per_minute=rate_per_minute,
        burst=burst,
        max_concurrent=max_concurrent,
        used=Usage(),
    )


def quotas_for(stub: StubAccess, **limits: object) -> StaticQuotaSource:
    """A quota for every team the stub knows (generous unless ``limits`` say otherwise)."""
    source = StaticQuotaSource()
    for builder in stub.builders.values():
        source.quotas[builder.team_id] = quota_state(
            builder.team_id,
            builder.event_id,
            **limits,  # type: ignore[arg-type]
        )
    return source
