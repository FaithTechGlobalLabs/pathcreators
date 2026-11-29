"""Take builder tokens back when a team or a builder loses access (outbox subscriber).

| Domain event | Tokens revoked |
| --- | --- |
| ``team.rejected`` | every token for the team |
| ``team.withdrawn`` | every token for the team |
| ``team.member_left`` / ``team.member_removed`` | that person's tokens for the team |
| ``team.builder_changed`` with ``is_builder: false`` | that person's tokens for the team |

Tokens are never *issued* from events: a builder gets one by approving `creator login` in the
browser. Revoking is database-only work, so it runs exactly once per event (outbox
guarantees), and it is idempotent anyway. The gateway's builder and team checks refuse such
requests even before this runs; revoking makes the refusal permanent and visible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.security.device.models import RevokedReason
from pathcreators.security.device.service import revoke_tokens

SUBSCRIBER_NAME = "builder-tokens-revoke"
ACTOR = audit.Actor.system("builder-tokens")

TEAM_WIDE = {
    "team.rejected": RevokedReason.TEAM_REJECTED,
    "team.withdrawn": RevokedReason.TEAM_WITHDRAWN,
}
PER_MEMBER = {
    "team.member_left": RevokedReason.MEMBER_LEFT,
    "team.member_removed": RevokedReason.MEMBER_REMOVED,
}


@subscriber(*TEAM_WIDE, *PER_MEMBER, "team.builder_changed", name=SUBSCRIBER_NAME)
async def revoke_builder_tokens(db: AsyncSession, event: DomainEvent) -> None:
    team_id = uuid.UUID(str(event.payload["team_id"]))
    now = datetime.now(UTC)
    if event.type in TEAM_WIDE:
        await revoke_tokens(db, team_id=team_id, reason=TEAM_WIDE[event.type], now=now, actor=ACTOR)
        return
    if event.type == "team.builder_changed":
        if event.payload.get("is_builder") is not False:
            return
        reason = RevokedReason.NO_LONGER_BUILDER
    else:
        reason = PER_MEMBER[event.type]
    user_id = uuid.UUID(str(event.payload["user_id"]))
    await revoke_tokens(db, team_id=team_id, user_id=user_id, reason=reason, now=now, actor=ACTOR)
