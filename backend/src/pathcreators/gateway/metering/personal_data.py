"""Usage records in the personal-data extension point (E14.S5, ``pathcreators.privacy``).

Registers the ``usage.records`` retention policy and a ``usage`` section in a member's data
export (``retention.py``). Account deletion needs no erase step: ``builder_id`` is a foreign
key to ``users`` with ``ON DELETE SET NULL``, so a deleted builder's usage keeps counting
towards the team's spend without them.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.metering.retention import (
    POLICY_NAME,
    describe,
    export_usage,
    usage_retention,
)
from pathcreators.privacy import personal_data_source, retention_policy


@retention_policy(POLICY_NAME, description=describe())
async def run_usage_retention(db: AsyncSession, now: datetime) -> int:
    return await usage_retention(db, now)


personal_data_source("usage", export=export_usage)
