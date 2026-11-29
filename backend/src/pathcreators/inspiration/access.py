"""Who may search from the team page: any signed-in member of the team (DES-06), under the same
rules as the design gateway's MCP tools (DES-05).

The design gateway's access pipeline starts from a builder token. On the team page the person
is already signed in to the web app, so the first step reads a **member pass** instead: an
opaque string the API builds itself, after checking the web session, from the session id, the
person and the team in the URL. It never comes from the browser and is never sent to it. The
rest are the gateways' own steps:

1. ``token``: the member pass names a membership that exists (``MemberPasses``).
2. ``builder``: the person is not suspended (GW-08). Unlike the AI gateway, being a builder
   isn't needed: participants may browse (DES-06).
3. ``team``: the team is approved and not suspended (``DbTeamDirectory``).
4. ``window``: now is inside the event's window, with close early and extend (``DbEventWindows``).

Answers are cached for ``ttl_seconds`` (the builder-token cache time, as in the gateway). With
Redis, ``service.web_search_running`` attaches the gateway's ``AccessCacheListener``, so a
suspension, a restore or a close applies at once; without it, within that bound.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.teams.models import Membership
from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from pathcreators.gateway.access.pipeline import (
    AccessPipeline,
    BuilderStatus,
    BuilderStep,
    EventWindowStep,
    TeamApprovedStep,
    TokenClaims,
    TokenStep,
)
from pathcreators.gateway.window.source import DbEventWindows

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
PASS_PREFIX = "web-member"  # noqa: S105 - a label, not a secret


def member_pass(session_id: uuid.UUID, user_id: uuid.UUID, team_id: uuid.UUID) -> str:
    """The member pass for a signed-in person on a team. Built only by the API, after the web
    session was checked; never accepted from a request."""
    return f"{PASS_PREFIX}:{session_id}:{user_id}:{team_id}"


def _parse(value: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID] | None:
    prefix, _, rest = value.partition(":")
    parts = rest.split(":")
    if prefix != PASS_PREFIX or len(parts) != 3:
        return None
    try:
        session_id, user_id, team_id = (uuid.UUID(p) for p in parts)
    except ValueError:
        return None
    return session_id, user_id, team_id


class MemberPasses:
    """The ``TokenVerifier`` for member passes: claims for a membership that exists, with the
    web session as the token id and the person in the builder's place (metering counts per
    person, ``design_usage.builder_id`` is a user)."""

    def __init__(self, session: SessionFactory) -> None:
        self._session = session

    async def verify(self, token: str) -> TokenClaims | None:
        parsed = _parse(token)
        if parsed is None:
            return None
        session_id, user_id, team_id = parsed
        async with self._session() as db:
            event_id = await db.scalar(
                select(Membership.event_id).where(
                    Membership.user_id == user_id, Membership.team_id == team_id
                )
            )
        if event_id is None:
            return None
        return TokenClaims(
            token_id=session_id, builder_id=user_id, team_id=team_id, event_id=event_id
        )


class DbMemberDirectory(DbBuilderDirectory):
    """The ``BuilderDirectory`` for the team page: not suspended for the event, builder or not.

    Derived from the AI gateway's ``DbBuilderDirectory`` rather than a copy of it: the same
    query, cache and ``forget_access`` (so a suspension or restore published on Redis applies
    at once, ``AccessCacheListener``). Only the builder flag is ignored. Its answer can't tell
    "not a builder" from "not on the team", so being on the team is checked by the token step
    (``MemberPasses``), which looks the membership up on every request, uncached, before this
    step runs: a person who left the team never reaches it.
    """

    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus:
        status = await super().builder_status(builder_id, team_id)
        return BuilderStatus(on_team=True, suspended=status.suspended)


def member_pipeline(session: SessionFactory, *, ttl_seconds: float = 10.0) -> AccessPipeline:
    """member pass → still on the team → team approved → event window."""
    return AccessPipeline(
        [
            TokenStep(MemberPasses(session)),
            BuilderStep(DbMemberDirectory(session, ttl_seconds=ttl_seconds)),
            TeamApprovedStep(DbTeamDirectory(session, ttl_seconds=ttl_seconds)),
            EventWindowStep(DbEventWindows(session, ttl_seconds=ttl_seconds)),
        ]
    )
