"""The close policy's personal data (E13.S2, NFR-11).

* ``team_close_downloads``: the database download links a member asked for (who, when, used
  or not). Shown in their export; they go with the account (``users`` cascade) and seven days
  after they expire (the audit log keeps each download).
* ``team_closes.transfer_requested_by_user_id`` / ``transfer_to_login``: the leader who asked
  for the repository and the GitHub login it went to. Shown in the leader's export; the
  person reference is cleared with the account (``SET NULL``), the login stays with the
  team's close record (the repository is theirs now, under that name).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.teams.models import Team
from pathcreators.orchestrator.state.models import TeamClose, TeamCloseDownload
from pathcreators.privacy import personal_data_source, retention_policy

POLICY = "team_close.download_links"
KEEP_AFTER_EXPIRY = timedelta(days=7)


@retention_policy(POLICY, description="Database download links, 7 days after they expire.")
async def delete_old_links(db: AsyncSession, now: datetime) -> int:
    result = await db.execute(
        delete(TeamCloseDownload)
        .where(TeamCloseDownload.expires_at < now - KEEP_AFTER_EXPIRY)
        .returning(TeamCloseDownload.id)
    )
    return len(result.all())


async def export_close(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    links = await db.execute(
        select(TeamCloseDownload, Team.name)
        .join(TeamClose, TeamClose.id == TeamCloseDownload.close_id)
        .join(Team, Team.id == TeamClose.team_id)
        .where(TeamCloseDownload.user_id == user_id)
        .order_by(TeamCloseDownload.created_at)
    )
    transfers = await db.execute(
        select(TeamClose, Team.name)
        .join(Team, Team.id == TeamClose.team_id)
        .where(TeamClose.transfer_requested_by_user_id == user_id)
        .order_by(TeamClose.transfer_requested_at)
    )
    return {
        "database_downloads": [
            {
                "team": name,
                "requested_at": link.created_at.isoformat(),
                "expires_at": link.expires_at.isoformat(),
                "downloaded_at": link.downloaded_at.isoformat() if link.downloaded_at else None,
            }
            for link, name in links
        ],
        "repository_transfers": [
            {
                "team": name,
                "requested_at": c.transfer_requested_at.isoformat()
                if c.transfer_requested_at
                else None,
                "to_github_login": c.transfer_to_login,
                "transferred_at": c.transferred_at.isoformat() if c.transferred_at else None,
            }
            for c, name in transfers
        ],
    }


personal_data_source("team_close", export=export_close)
