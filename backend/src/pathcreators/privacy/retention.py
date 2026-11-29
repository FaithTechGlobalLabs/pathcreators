"""Apply the retention policies (``registry.py``): each in its own transaction, each audited.

``run_retention`` is the unit of work behind the ``privacy.retention`` job and
``python -m pathcreators.privacy retention``. A policy that fails is logged and the others
still run; the run then raises ``RetentionFailedError`` so the job retries. A policy that touched
rows writes one ``privacy.retention_applied`` audit entry (the policy name and a count, never
what was removed) in the same transaction as the change.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.privacy.registry import RetentionPolicy, load_personal_data, policies

log = structlog.get_logger(__name__)

ACTOR = audit.Actor.system("privacy-retention")


class RetentionFailedError(RuntimeError):
    """At least one policy failed; the others ran."""


class UnknownPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Outcome:
    policy: str
    removed: int | None
    """Rows deleted or anonymised; None when the policy didn't run (see ``skipped``)."""
    skipped: str | None = None
    error: str | None = None


def select_policies(
    names: Iterable[str] | None = None, *, scheduled_only: bool = False
) -> list[RetentionPolicy]:
    load_personal_data()
    found = policies.all()
    if names is not None:
        wanted = set(names)
        unknown = wanted - {p.name for p in found}
        if unknown:
            raise UnknownPolicyError(f"no retention policy called {', '.join(sorted(unknown))}")
        found = [p for p in found if p.name in wanted]
    if scheduled_only:
        found = [p for p in found if p.scheduled]
    return found


async def _apply(
    database: Database, policy: RetentionPolicy, now: datetime, dry_run: bool
) -> Outcome:
    if dry_run and not policy.dry_run_safe:
        return Outcome(policy.name, None, skipped="not counted in a dry run")
    async with database.session() as db:
        try:
            removed = await policy.run(db, now)
            if dry_run:
                await db.rollback()
                return Outcome(policy.name, removed)
            if removed:
                await audit.record(
                    db,
                    actor=ACTOR,
                    action="privacy.retention_applied",
                    target_type="retention_policy",
                    target_id=policy.name,
                    details={"removed": removed},
                )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            log.exception("privacy.retention_failed", policy=policy.name)
            return Outcome(policy.name, None, error=type(exc).__name__)
    if removed:
        log.info("privacy.retention_applied", policy=policy.name, removed=removed)
    return Outcome(policy.name, removed)


async def run_retention(
    database: Database,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    names: Iterable[str] | None = None,
    scheduled_only: bool = False,
    raise_on_failure: bool = True,
) -> list[Outcome]:
    """Run the chosen policies (all by default). ``dry_run`` counts and rolls back."""
    now = now or datetime.now(UTC)
    outcomes = [
        await _apply(database, policy, now, dry_run)
        for policy in select_policies(names, scheduled_only=scheduled_only)
    ]
    failed = [o.policy for o in outcomes if o.error]
    if failed and raise_on_failure:
        raise RetentionFailedError(f"retention policies failed: {', '.join(failed)}")
    return outcomes
