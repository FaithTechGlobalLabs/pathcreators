"""Requests about a team's close, as database writes only (E13.S2). Like ``service.py`` they
run in any process, take the team's advisory lock without waiting (``busy`` if its job holds
it), are audited and commit; the worker's orchestrator carries them out.

* ``request_transfer``: the leader takes the repository to their own GitHub account, within
  the offer (D-10, ADR-004). Only the requesting leader's own **verified** GitHub id from the
  intake can be the target (never a typed login); the worker re-reads its login by id. The
  transfer is due only after a notice period, during which every member has been emailed and
  any of them, or the event's managers, may cancel (``cancel_transfer``).
* ``retry_step``: an event manager tries a failed step again, with a fresh set of attempts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.orchestrator.framework.close import close_of, new_step, steps_of
from pathcreators.orchestrator.framework.service import (
    EnvironmentRequestError,
    lock_or_busy,
    queue_after_commit,
)
from pathcreators.orchestrator.state.models import (
    CLOSE_STEP_DONE,
    CloseStep,
    CloseStepState,
    TeamClose,
    TeamCloseStep,
)

ACTIVE_STATES = frozenset(
    {
        CloseStepState.PENDING.value,
        CloseStepState.IN_PROGRESS.value,
        CloseStepState.RETRYING.value,
        CloseStepState.WAITING.value,
    }
)


def _requeue(row: TeamCloseStep) -> None:
    row.state = CloseStepState.PENDING.value
    row.attempts = 0
    row.next_attempt_at = None
    row.last_error = None
    row.finished_at = None


async def request_transfer(
    session: AsyncSession,
    team_id: uuid.UUID,
    *,
    actor: audit.Actor,
    github_user_id: int,
    github_login: str,
    repo: tuple[int, str | None, str | None],
    notice: timedelta,
    now: datetime | None = None,
) -> TeamClose:
    """Queue the transfer of the team's repository to ``github_user_id``. The caller has
    checked that ``actor`` is the leader and that the id is their verified account; ``repo``
    is the repository's (GitHub id, full name, address)."""
    now = now or datetime.now(UTC)
    close = await close_of(session, team_id)
    if close is None or close.environment_id is None:
        raise EnvironmentRequestError(
            "not_closed", "This becomes possible once the event has closed."
        )
    await lock_or_busy(session, team_id)
    rows = await steps_of(session, close.id)
    offer = rows.get(CloseStep.REPO_OFFER_END.value)
    if offer is None or offer.state in CLOSE_STEP_DONE or offer.due_at <= now:
        raise EnvironmentRequestError(
            "offer_over",
            "The offer to move the repository has ended. It stays in FaithTech's "
            "GitHub, read-only.",
        )
    if close.transferred_at is not None:
        raise EnvironmentRequestError("already_moved", "The repository has moved already.")
    row = rows.get(CloseStep.REPO_TRANSFER.value)
    if row is not None and row.state in ACTIVE_STATES:
        raise EnvironmentRequestError("already_requested", "The move is under way already.")
    if close.repo_github_id is None:
        close.repo_github_id, close.repo_full_name, close.repo_html_url = repo
    close.transfer_to_github_id = github_user_id
    close.transfer_to_login = github_login
    close.transfer_requested_by_user_id = actor.user_id
    close.transfer_requested_at = now
    close.transfer_notice_until = now + notice
    close.transfer_cancelled_at = None
    close.transfer_cancelled_by_user_id = None
    close.transfer_asked_at = None
    if row is None:
        session.add(new_step(close, CloseStep.REPO_TRANSFER, close.transfer_notice_until))
    else:
        _requeue(row)
        row.due_at = close.transfer_notice_until
        row.details = {}
    await audit.record(
        session,
        actor=actor,
        action="team_close.transfer_requested",
        target_type="team_close",
        target_id=close.id,
        event_id=close.event_id,
        team_id=team_id,
        details={
            "github_user_id": github_user_id,
            "notice_until": close.transfer_notice_until.isoformat(),
        },
    )
    await session.commit()
    return close


async def cancel_transfer(
    session: AsyncSession, team_id: uuid.UUID, *, actor: audit.Actor, now: datetime | None = None
) -> TeamClose:
    """Cancel a requested transfer during its notice period (any member, or the event's
    managers; the caller checks who). After the notice it has started and can't be."""
    now = now or datetime.now(UTC)
    close = await close_of(session, team_id)
    if close is None:
        raise EnvironmentRequestError("not_closed", "This team's event hasn't closed yet.", 404)
    await lock_or_busy(session, team_id)
    row = (await steps_of(session, close.id)).get(CloseStep.REPO_TRANSFER.value)
    if row is None or row.state not in ACTIVE_STATES:
        raise EnvironmentRequestError(
            "nothing_to_cancel", "There is no move of the repository to cancel."
        )
    if (
        row.state != CloseStepState.PENDING.value
        or close.transfer_asked_at is not None
        or close.transfer_notice_until is None
        or close.transfer_notice_until <= now
    ):
        raise EnvironmentRequestError(
            "too_late", "The move has started already, so it can't be cancelled."
        )
    row.state = CloseStepState.SKIPPED.value
    row.finished_at = now
    row.details = {**(row.details or {}), "reason": "cancelled"}
    close.transfer_cancelled_at = now
    close.transfer_cancelled_by_user_id = actor.user_id
    await audit.record(
        session,
        actor=actor,
        action="team_close.transfer_cancelled",
        target_type="team_close",
        target_id=close.id,
        event_id=close.event_id,
        team_id=team_id,
    )
    await session.commit()
    return close


async def retry_step(
    session: AsyncSession, team_id: uuid.UUID, step: str, *, actor: audit.Actor
) -> TeamClose:
    """Run a failed step again with fresh attempts (a person fixed the cause)."""
    close = await close_of(session, team_id)
    if close is None:
        raise EnvironmentRequestError("not_closed", "This team's event hasn't closed yet.", 404)
    await lock_or_busy(session, team_id)
    row = (await steps_of(session, close.id)).get(step)
    if row is None:
        raise EnvironmentRequestError("unknown_step", f"There is no step called {step!r}.", 404)
    if row.state not in (CloseStepState.FAILED.value, CloseStepState.RETRYING.value):
        raise EnvironmentRequestError(
            "nothing_to_retry", "That step hasn't failed, so there is nothing to retry."
        )
    _requeue(row)
    await audit.record(
        session,
        actor=actor,
        action="team_close.step_retry_requested",
        target_type="team_close",
        target_id=close.id,
        event_id=close.event_id,
        team_id=team_id,
        details={"step": step},
    )
    queue_after_commit(session, team_id)
    await session.commit()
    return close
