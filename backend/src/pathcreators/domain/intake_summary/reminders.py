"""Intake reminders (INT-05): at T-7 and T-2 days (configurable), everyone whose intake is
incomplete, or whose GitHub username isn't confirmed, gets an email that calls out the
username first.

**Which reminder.** For an event that hasn't started, the reminder due is the latest one whose
time has passed: between T-7 and T-2 it is the 7-day one, from T-2 on the 2-day one. A
reminder whose moment was missed (the worker was down, or the person joined late) is sent
late, but an older one is never sent once a newer one is due: nobody gets two on one day.

**Never twice** (``models.IntakeReminder``): each email is claimed in the database first,
under a unique key per event, person and reminder, then sent, then marked sent and audited.
A failed send (any error) releases the claim and the job fails, so the worker retries it with
backoff; the people already reminded are skipped on the retry. Only a cancellation keeps the
claim (it is unknown whether the email left); each run reports claims stuck in ``sending``
for over ``PATHCREATORS_INTAKE_REMINDER_STUCK_MINUTES`` (``surface_stuck_claims``).

**When**: days are counted in the event's own time zone, at the event's wall-clock start
time, so a daylight-saving change in between doesn't shift a reminder by an hour.

Who: members of teams still taking part (pending, approved, rejected), with the intake's own
rules for "incomplete" (``domain/intake/service.py``). An unsupported laptop alone doesn't
trigger a reminder: the wizard already told them, and the organiser sees it on the summary.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceMatrix
from pathcreators.domain.intake.service import IntakeStatus
from pathcreators.domain.intake_summary.models import IntakeReminder, ReminderStatus
from pathcreators.domain.intake_summary.service import MemberFacts, members_of, reminder_moment
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates
from pathcreators.observability.metrics import gauge

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.domain.intake_summary", "email_templates")
ACTOR = audit.Actor.system("reminders")

OTHER_ANSWERS = {
    "skill_level": "your experience",
    "roles": "what you'd like to work on",
    "device_os": "your laptop",
}


class ReminderDeliveryError(RuntimeError):
    """Some reminders couldn't be sent; the job is retried and sends only those."""


@dataclass
class ReminderReport:
    events: int = 0
    sent: int = 0
    already_sent: int = 0
    failed: int = 0
    stuck: int = 0
    sent_to: list[uuid.UUID] = field(default_factory=list)


def reminder_due(
    starts_at: datetime, days_before: list[int], now: datetime, timezone: str = "UTC"
) -> int | None:
    """The reminder due now for an event starting at ``starts_at`` (its number of days), or
    None: the event has started, or no reminder's moment has come yet. Days are counted in
    the event's time zone (``service.reminder_moment``)."""
    if now >= starts_at:
        return None
    passed = [d for d in days_before if now >= reminder_moment(starts_at, timezone, d)]
    return min(passed) if passed else None


def needs_reminder(member: MemberFacts) -> bool:
    return member.status != IntakeStatus.COMPLETE or member.github_unverified


def _when(moment: datetime, timezone: str) -> str:
    local = moment.astimezone(ZoneInfo(timezone))
    return f"on {local:%A} {local.day} {local:%B} at {local:%H:%M} ({timezone})"


def intake_link(public_base_url: str, member: MemberFacts) -> str:
    base = f"{public_base_url.rstrip('/')}/teams/{member.team.id}/intake"
    return f"{base}?step=github" if member.github_missing or member.github_unverified else base


async def _claim(
    database: Database, event: Event, member: MemberFacts, days_before: int
) -> uuid.UUID | None:
    async with database.session() as db:
        claimed = await db.scalar(
            insert(IntakeReminder)
            .values(
                event_id=event.id,
                team_id=member.team.id,
                user_id=member.user_id,
                days_before=days_before,
                status=ReminderStatus.SENDING.value,
                missing=member.missing,
            )
            .on_conflict_do_nothing(constraint="uq_intake_reminders_once")
            .returning(IntakeReminder.id)
        )
        await db.commit()
    return claimed


async def _mark_sent(
    database: Database, claim: uuid.UUID, event: Event, member: MemberFacts, days_before: int
) -> None:
    async with database.session() as db:
        await db.execute(
            update(IntakeReminder)
            .where(IntakeReminder.id == claim)
            .values(status=ReminderStatus.SENT.value, sent_at=datetime.now(UTC))
        )
        await audit.record(
            db,
            actor=ACTOR,
            action="intake.reminder_sent",
            target_type="user",
            target_id=member.user_id,
            event_id=event.id,
            team_id=member.team.id,
            details={
                "days_before": days_before,
                "missing": member.missing,
                "github": "missing"
                if member.github_missing
                else "unverified"
                if member.github_unverified
                else "ok",
            },
        )
        await db.commit()


async def _release(database: Database, claim: uuid.UUID) -> None:
    async with database.session() as db:
        await db.execute(delete(IntakeReminder).where(IntakeReminder.id == claim))
        await db.commit()


STUCK = gauge(
    "pathcreators_intake_reminders_stuck",
    "Reminder emails claimed but never confirmed sent (a worker stopped mid-send).",
)


async def surface_stuck_claims(database: Database, *, older_than: timedelta) -> int:
    """Claims left in ``sending`` longer than ``older_than``: the worker stopped between
    claiming and confirming. They are never resent automatically (the email may have left);
    this logs them at error level (Sentry) and sets ``pathcreators_intake_reminders_stuck``.
    To resend one, delete its row in ``intake_reminders``."""
    async with database.session() as db:
        stuck = list(
            (
                await db.execute(
                    select(IntakeReminder.id, IntakeReminder.event_id, IntakeReminder.days_before)
                    .where(
                        IntakeReminder.status == ReminderStatus.SENDING.value,
                        IntakeReminder.created_at < func.now() - older_than,
                    )
                    .order_by(IntakeReminder.created_at)
                )
            ).all()
        )
    STUCK.set(len(stuck))
    if stuck:
        log.error(
            "intake.reminder_stuck",
            count=len(stuck),
            reminder_ids=[str(r.id) for r in stuck[:20]],
            event_ids=sorted({str(r.event_id) for r in stuck})[:20],
        )
    return len(stuck)


async def send_due_reminders(
    database: Database,
    *,
    email: EmailService,
    matrix: DeviceMatrix,
    settings: IntakeReminderSettings,
    public_base_url: str,
    now: datetime | None = None,
    event_id: uuid.UUID | None = None,
) -> ReminderReport:
    """Send every reminder that is due (module docstring). Raises
    ``ReminderDeliveryError`` after trying everyone if any email failed."""
    now = now or datetime.now(UTC)
    report = ReminderReport()
    if not settings.intake_reminders_enabled:
        return report
    report.stuck = await surface_stuck_claims(
        database, older_than=timedelta(minutes=settings.intake_reminder_stuck_minutes)
    )
    horizon = now + timedelta(days=max(settings.intake_reminder_days_before))
    query = select(Event).where(Event.starts_at > now, Event.starts_at <= horizon)
    if event_id is not None:
        query = query.where(Event.id == event_id)
    async with database.session() as db:
        events = list((await db.scalars(query.order_by(Event.starts_at))).all())
    for event in events:
        days_before = reminder_due(
            event.starts_at, settings.intake_reminder_days_before, now, event.timezone
        )
        if days_before is None:
            continue
        report.events += 1
        async with database.session() as db:
            members = [
                m for m in await members_of(db, matrix, event_id=event.id) if needs_reminder(m)
            ]
        for member in members:
            claim = await _claim(database, event, member, days_before)
            if claim is None:
                report.already_sent += 1
                continue
            try:
                await email.send_template(
                    TEMPLATES,
                    "intake_reminder",
                    to=member.email,
                    name=member.display_name,
                    event_name=event.name,
                    when=_when(event.starts_at, event.timezone),
                    github_missing=member.github_missing,
                    github_unverified=member.github_unverified,
                    others=[OTHER_ANSWERS[f] for f in member.missing if f in OTHER_ANSWERS],
                    link=intake_link(public_base_url, member),
                )
            except EmailDeliveryError:
                await _release(database, claim)
                report.failed += 1
                continue
            except Exception:
                # Anything else (a template bug, a broken address): not sent, so release the
                # claim and fail the job. Only a cancellation (the worker stopping mid-send)
                # keeps the claim: whether the email left is unknown, and twice is worse than
                # never; the stuck-claim check below surfaces it.
                await _release(database, claim)
                raise
            await _mark_sent(database, claim, event, member, days_before)
            report.sent += 1
            report.sent_to.append(member.user_id)
    log.info(
        "intake.reminders_checked",
        events=report.events,
        sent=report.sent,
        already_sent=report.already_sent,
        failed=report.failed,
    )
    if report.failed:
        raise ReminderDeliveryError(
            f"{report.failed} reminder(s) could not be sent; they will be retried"
        )
    return report
