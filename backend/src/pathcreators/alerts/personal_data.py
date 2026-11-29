"""Token-network sightings in the personal-data extension point (E14.S5, NFR-11).

* ``alerts.token_networks`` retention: sightings older than
  ``PATHCREATORS_ALERTS_SIGHTING_RETENTION_HOURS`` (24) are deleted. The anomaly rule only
  looks back minutes; the day kept is for a manager looking into a flag.
* Export section ``token_networks``: a member's own sightings (minute, hashed network, request
  count) for each of their sign-ins. The hash is shown as stored: it can't be turned back into
  an address.
* Account deletion needs no erase step: sightings cascade with the builder token, which
  cascades with the user.

Alert states hold no personal data beyond a token or builder id in ``details`` and go with
their event.

**Names leave PathCreators for the chat service.** When an event manager sets a chat webhook,
each alert posted there carries the team's name, the event's name and, for a misused sign-in,
the builder's display name, to whatever service the webhook belongs to (Slack or similar), under
that service's own retention. Emails to managers carry the same names. No addresses, tokens or
network hashes are ever sent.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.models import TokenNetworkSighting
from pathcreators.alerts.settings import AlertSettings
from pathcreators.privacy import personal_data_source, retention_policy
from pathcreators.security.device.models import BuilderToken
from pathcreators.settings import get_settings

POLICY_NAME = "alerts.token_networks"


def _hours() -> int:
    return get_settings(AlertSettings).alerts_sighting_retention_hours


@retention_policy(
    POLICY_NAME,
    description="Hashed networks each builder token was used from (for misuse flags) are "
    f"deleted after {_hours()} hours (PATHCREATORS_ALERTS_SIGHTING_RETENTION_HOURS).",
)
async def sighting_retention(db: AsyncSession, now: datetime) -> int:
    gone = await db.execute(
        delete(TokenNetworkSighting)
        .where(TokenNetworkSighting.minute < now - timedelta(hours=_hours()))
        .returning(TokenNetworkSighting.id)
    )
    return len(gone.all())


async def export_sightings(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(
            TokenNetworkSighting.token_id,
            TokenNetworkSighting.team_id,
            TokenNetworkSighting.minute,
            TokenNetworkSighting.network_ref,
            TokenNetworkSighting.family,
            TokenNetworkSighting.requests,
        )
        .join(BuilderToken, BuilderToken.id == TokenNetworkSighting.token_id)
        .where(BuilderToken.user_id == user_id)
        .order_by(TokenNetworkSighting.minute, TokenNetworkSighting.network_ref)
    )
    return [
        {
            "sign_in_id": str(r.token_id),
            "team_id": str(r.team_id),
            "minute": r.minute.isoformat(),
            "network": r.network_ref,
            "ip_version": r.family,
            "requests": r.requests,
        }
        for r in rows
    ]


personal_data_source("token_networks", export=export_sightings)
