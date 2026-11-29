"""F-19: one request's access result never answers another's. The harness serves the gateway
through its lifespan state, which (unlike uvicorn) is one dict shared by every request, so this
also proves the answer lives in the request's own scope."""

from __future__ import annotations

import asyncio

from pathcreators.gateway.access.pipeline import TeamStatus
from tests.design_gateway.support import design_gateway, text_of


async def test_a_suspended_team_doesnt_refuse_another_teams_calls() -> None:
    async with design_gateway() as h:
        other_team = h.stub.add_team()
        other = h.builder(team_id=other_team)
        h.stub.teams[h.team_id] = TeamStatus(approved=True, suspended=True)
        refused = await h.call("search_screens", {"query": "checkout"})
        assert refused.isError
        assert "paused" in text_of(refused)
        allowed = await h.call("search_screens", {"query": "checkout"}, token=other)
        assert not allowed.isError, text_of(allowed)


async def test_concurrent_calls_each_get_their_own_answer() -> None:
    async with design_gateway() as h:
        other_team = h.stub.add_team()
        other = h.builder(team_id=other_team)
        h.stub.teams[h.team_id] = TeamStatus(approved=True, suspended=True)
        results = await asyncio.gather(
            *(
                h.call("search_screens", {"query": "checkout"}, token=token)
                for token in [h.token, other] * 4
            )
        )
        assert [r.isError for r in results] == [True, False] * 4
