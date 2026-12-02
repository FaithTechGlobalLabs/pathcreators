"""A builder's own Creator sign-ins, for "Connected computers" on the account page (X-10).

* ``my_sign_ins``: every builder token of the person that isn't revoked and hasn't passed its
  hard cap, newest first, with its team and event, whether it works right now, and when it was
  last used. Last use comes from what the gateways already record, never a write per request:
  the latest AI usage record (``ai_usage_records``, kept for the event) or token sighting
  (``token_network_sightings``, AI and design requests, kept 24 hours) for that token. Three
  statements whatever the number of tokens.
* ``revoke_my_sign_in``: sign one of them out, from the browser. The lock order is the one in
  ``pathcreators.security.revocation`` (the account row, then the token row). The revocation is
  audited (``builder_token.revoked``, ``via: web``) and noted, so the caller's
  ``revocations.announce`` after the commit makes every gateway replica drop the token at once.
  Someone else's token, or an unknown id, is ``None`` (the API answers 404, revealing nothing).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.models import TokenNetworkSighting
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.metering.models import AIUsageRecord
from pathcreators.security.device.models import BuilderToken, RevokedReason
from pathcreators.security.device.service import revoke_token
from pathcreators.security.revocation import lock_user

MAX_LISTED = 50


@dataclass(frozen=True)
class SignIn:
    token: BuilderToken
    team_name: str
    team_status: str
    event_name: str
    access_ends_at: datetime
    """When it stops working as the event stands now (window close + grace, hard cap)."""
    active: bool
    """It works now. False once the event's window plus grace has passed (an extension can
    bring it back until the hard cap)."""
    last_used_at: datetime | None


async def _last_used(db: AsyncSession, tokens: list[BuilderToken]) -> dict[uuid.UUID, datetime]:
    if not tokens:
        return {}
    ids = [t.id for t in tokens]
    teams = list({t.team_id for t in tokens})
    seen: dict[uuid.UUID, datetime] = {}
    usage = await db.execute(
        select(AIUsageRecord.token_id, func.max(AIUsageRecord.occurred_at))
        # team_id first, so the (team_id, occurred_at) index narrows the scan.
        .where(AIUsageRecord.team_id.in_(teams), AIUsageRecord.token_id.in_(ids))
        .group_by(AIUsageRecord.token_id)
    )
    sightings = await db.execute(
        select(TokenNetworkSighting.token_id, func.max(TokenNetworkSighting.minute))
        .where(TokenNetworkSighting.token_id.in_(ids))
        .group_by(TokenNetworkSighting.token_id)
    )
    for token_id, at in [*usage.all(), *sightings.all()]:
        if token_id is None or at is None:
            continue
        if token_id not in seen or at > seen[token_id]:
            seen[token_id] = at
    return seen


async def my_sign_ins(
    db: AsyncSession, user_id: uuid.UUID, *, now: datetime, grace: timedelta
) -> list[SignIn]:
    rows = (
        await db.execute(
            select(BuilderToken, Team.name, Team.status, Event.name, Event.window_closes_at)
            .join(Team, Team.id == BuilderToken.team_id)
            .join(Event, Event.id == BuilderToken.event_id)
            .where(
                BuilderToken.user_id == user_id,
                BuilderToken.revoked_at.is_(None),
                BuilderToken.expires_at > now,
            )
            .order_by(BuilderToken.created_at.desc(), BuilderToken.id)
            .limit(MAX_LISTED)
        )
    ).all()
    last = await _last_used(db, [row[0] for row in rows])
    out: list[SignIn] = []
    for token, team_name, team_status, event_name, closes_at in rows:
        ends = min(token.expires_at, closes_at + grace)
        out.append(
            SignIn(
                token=token,
                team_name=team_name,
                team_status=team_status,
                event_name=event_name,
                access_ends_at=ends,
                active=ends > now,
                last_used_at=last.get(token.id),
            )
        )
    return out


async def revoke_my_sign_in(
    db: AsyncSession, user_id: uuid.UUID, token_id: uuid.UUID, *, now: datetime
) -> bool | None:
    """Revoke ``token_id`` if it is ``user_id``'s. True if it was revoked now, False if it
    already was (nothing changes), None if there is no such token of theirs. Does not commit."""
    await lock_user(db, user_id)
    token = (
        await db.execute(
            select(BuilderToken)
            .where(BuilderToken.id == token_id, BuilderToken.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if token is None:
        return None
    if token.revoked_at is not None:
        return False
    await revoke_token(
        db,
        token,
        reason=RevokedReason.SIGNED_OUT,
        now=now,
        actor=audit.Actor.user(user_id),
        via="web",
    )
    return True
