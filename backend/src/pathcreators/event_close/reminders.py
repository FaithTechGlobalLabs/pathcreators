"""Close reminders (CLS-04): the day before and an hour before an event's AI window closes,
every member of every approved team gets an email that says when access ends and how to keep
their work: commit and push it, export the Miro board; the repository stays in the FaithTech
org, and the team page shows what happens next. What happens to the repository, app and
database (D-10) is described only once the close policy runs (``close_policy_enabled``,
E13.S2), so nobody is promised what won't happen.

**Which reminder.** The day-before one goes from T-24 h until T-12 h; later than that it would
read oddly, so a late one is skipped and the last-hour one follows at T-1 h. A window shorter
than a day (a build night) gets only the last-hour one. Nothing is sent once the window has
closed (an early close included).

**When**: "the day before" is the same wall-clock time a calendar day earlier in the event's
own time zone (a clock change in between doesn't move it by an hour), and the email shows
times in that zone, as the event shows them.

**Never twice** (``models.CloseReminder``): each email is claimed in the database first, under
a unique key per event, person, reminder and closing time, then sent, then marked sent and
audited (``event.close_reminder_sent``). An extension moves the closing time, so the reminder
due for the new time goes out once more, with the new time. A failed send releases the claim
and the job fails, so the worker retries it with backoff; the people already reminded are
skipped. Only a cancellation keeps the claim (it is unknown whether the email left); each run
reports claims stuck in ``sending`` (``surface_stuck_claims``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.boards.models import BoardState, TeamBoard
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.domain.users.models import User
from pathcreators.event_close.models import CloseReminder, ReminderStatus
from pathcreators.event_close.settings import EventCloseSettings
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates
from pathcreators.observability.metrics import gauge
from pathcreators.team_repos.models import TeamRepository

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.event_close", "email_templates")
TEMPLATE = "close_reminder"
ACTOR = audit.Actor.system("reminders")
DAY_BEFORE = 24
HOUR_BEFORE = 1
DAY_BEFORE_UNTIL = timedelta(hours=12)
"""The day-before reminder is not sent later than this before the close."""

STUCK = gauge(
    "pathcreators_event_close_reminders_stuck",
    "Close reminder emails claimed but never confirmed sent (a worker stopped mid-send).",
)


class ReminderDeliveryError(RuntimeError):
    """Some reminders couldn't be sent; the job is retried and sends only those."""


@dataclass
class ReminderReport:
    events: int = 0
    sent: int = 0
    already_sent: int = 0
    failed: int = 0
    stuck: int = 0
    sent_to: list[tuple[uuid.UUID, int]] = field(default_factory=list)
    """(user, hours_before) for each email sent."""


@dataclass(frozen=True)
class Recipient:
    user_id: uuid.UUID
    email: str
    name: str
    team_id: uuid.UUID
    team_name: str
    repo_url: str | None
    board_url: str | None


def _zone(timezone: str) -> tuple[ZoneInfo, str]:
    try:
        return ZoneInfo(timezone), timezone
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC"), "UTC"


def day_before(closes_at: datetime, timezone: str) -> datetime:
    """The same wall-clock time one calendar day earlier, in the event's zone. In UTC."""
    zone, _ = _zone(timezone)
    local = closes_at.astimezone(zone).replace(tzinfo=None) - timedelta(days=1)
    return local.replace(tzinfo=zone).astimezone(UTC)


def reminder_due(
    closes_at: datetime,
    now: datetime,
    timezone: str = "UTC",
    *,
    opens_at: datetime | None = None,
) -> int | None:
    """The reminder due now (24 or 1, its hours before the close), or ``None``: the window
    has closed, no reminder's moment has come, or the day-before one is too late (after
    T-12 h) or doesn't apply (a window shorter than a day)."""
    if now >= closes_at:
        return None
    if now >= closes_at - timedelta(hours=HOUR_BEFORE):
        return HOUR_BEFORE
    short = opens_at is not None and closes_at - opens_at < timedelta(days=1)
    if not short and day_before(closes_at, timezone) <= now < closes_at - DAY_BEFORE_UNTIL:
        return DAY_BEFORE
    return None


def clock(moment: datetime, timezone: str) -> str:
    """``10:00 pm`` in the event's zone (the voice guide's clock times)."""
    zone, _ = _zone(timezone)
    local = moment.astimezone(zone)
    return f"{local.hour % 12 or 12}:{local:%M} {'am' if local.hour < 12 else 'pm'}"


def when_long(moment: datetime, timezone: str) -> str:
    """``on Saturday 14 March at 10:00 pm (Asia/Beirut time)``."""
    zone, label = _zone(timezone)
    local = moment.astimezone(zone)
    return f"on {local:%A} {local.day} {local:%B} at {clock(moment, timezone)} ({label} time)"


def when_short(moment: datetime, timezone: str) -> str:
    """``Sat 14 Mar at 10:00 pm``, for a subject line."""
    zone, _ = _zone(timezone)
    local = moment.astimezone(zone)
    return f"{local:%a} {local.day} {local:%b} at {clock(moment, timezone)}"


def team_link(public_base_url: str, team_id: uuid.UUID) -> str:
    return f"{public_base_url.rstrip('/')}/teams/{team_id}"


async def recipients(database: Database, event_id: uuid.UUID) -> list[Recipient]:
    """Every member of the event's approved teams (accounts that aren't disabled), with
    their team's repository and Miro board links when there are any."""
    async with database.session() as db:
        rows = await db.execute(
            select(
                User.id,
                User.email,
                User.display_name,
                Team.id,
                Team.name,
                TeamRepository.html_url,
                TeamBoard.view_link,
                TeamBoard.state,
            )
            .join(Membership, Membership.user_id == User.id)
            .join(Team, Team.id == Membership.team_id)
            .outerjoin(TeamRepository, TeamRepository.team_id == Team.id)
            .outerjoin(TeamBoard, TeamBoard.team_id == Team.id)
            .where(
                Team.event_id == event_id,
                Team.status == TeamStatus.APPROVED.value,
                User.disabled_at.is_(None),
            )
            .order_by(Team.name, User.display_name, User.id)
        )
        return [
            Recipient(
                user_id=r[0],
                email=r[1],
                name=r[2],
                team_id=r[3],
                team_name=r[4],
                repo_url=r[5],
                board_url=r[6] if r[7] == BoardState.READY.value else None,
            )
            for r in rows
        ]


async def _claim(
    database: Database, event: Event, person: Recipient, hours_before: int
) -> uuid.UUID | None:
    async with database.session() as db:
        claimed = await db.scalar(
            insert(CloseReminder)
            .values(
                event_id=event.id,
                team_id=person.team_id,
                user_id=person.user_id,
                hours_before=hours_before,
                window_closes_at=event.window_closes_at,
                status=ReminderStatus.SENDING.value,
            )
            .on_conflict_do_nothing(constraint="uq_event_close_reminders_once")
            .returning(CloseReminder.id)
        )
        await db.commit()
    return claimed


async def _mark_sent(
    database: Database, claim: uuid.UUID, event: Event, person: Recipient, hours_before: int
) -> None:
    async with database.session() as db:
        await db.execute(
            update(CloseReminder)
            .where(CloseReminder.id == claim)
            .values(status=ReminderStatus.SENT.value, sent_at=datetime.now(UTC))
        )
        await audit.record(
            db,
            actor=ACTOR,
            action="event.close_reminder_sent",
            target_type="user",
            target_id=person.user_id,
            event_id=event.id,
            team_id=person.team_id,
            details={
                "hours_before": hours_before,
                "window_closes_at": event.window_closes_at.isoformat(),
            },
        )
        await db.commit()


async def _release(database: Database, claim: uuid.UUID) -> None:
    async with database.session() as db:
        await db.execute(delete(CloseReminder).where(CloseReminder.id == claim))
        await db.commit()


async def surface_stuck_claims(database: Database, *, older_than: timedelta) -> int:
    """Claims left in ``sending`` longer than ``older_than``: logged at error level (Sentry)
    and counted in ``pathcreators_event_close_reminders_stuck``. Never resent (the email may
    have left). To resend one, delete its row in ``event_close_reminders``."""
    async with database.session() as db:
        stuck = list(
            (
                await db.execute(
                    select(CloseReminder.id, CloseReminder.event_id)
                    .where(
                        CloseReminder.status == ReminderStatus.SENDING.value,
                        CloseReminder.created_at < func.now() - older_than,
                    )
                    .order_by(CloseReminder.created_at)
                )
            ).all()
        )
    STUCK.set(len(stuck))
    if stuck:
        log.error(
            "event_close.reminder_stuck",
            count=len(stuck),
            reminder_ids=[str(r.id) for r in stuck[:20]],
            event_ids=sorted({str(r.event_id) for r in stuck})[:20],
        )
    return len(stuck)


def email_context(
    event: Event,
    person: Recipient,
    hours_before: int,
    *,
    policy: ClosePolicySettings,
    public_base_url: str,
) -> dict[str, object]:
    return {
        "name": person.name,
        "event_name": event.name,
        "team_name": person.team_name,
        "hours_before": hours_before,
        "when": when_long(event.window_closes_at, event.timezone),
        "when_short": when_short(event.window_closes_at, event.timezone),
        "clock": clock(event.window_closes_at, event.timezone),
        "repo_url": person.repo_url,
        "board_url": person.board_url,
        "team_link": team_link(public_base_url, person.team_id),
        "close_policy": policy.close_policy_enabled,
        "repo_transfer_days": policy.close_policy_repo_transfer_days,
        "app_keep_days": policy.close_policy_app_keep_days,
        "database_keep_days": policy.close_policy_database_keep_days,
    }


async def send_due_reminders(
    database: Database,
    *,
    email: EmailService,
    settings: EventCloseSettings,
    public_base_url: str,
    policy: ClosePolicySettings | None = None,
    now: datetime | None = None,
    event_id: uuid.UUID | None = None,
) -> ReminderReport:
    """Send every close reminder that is due (module docstring). Raises
    ``ReminderDeliveryError`` after trying everyone if any email failed."""
    now = now or datetime.now(UTC)
    policy = policy or ClosePolicySettings()
    report = ReminderReport()
    if not settings.event_close_reminders_enabled:
        return report
    report.stuck = await surface_stuck_claims(
        database, older_than=timedelta(minutes=settings.event_close_reminder_stuck_minutes)
    )
    # 25 h: a clock change can make "the same time yesterday" 25 hours before the close.
    query = select(Event).where(
        Event.window_closes_at > now, Event.window_closes_at <= now + timedelta(hours=25)
    )
    if event_id is not None:
        query = query.where(Event.id == event_id)
    async with database.session() as db:
        events = list((await db.scalars(query.order_by(Event.window_closes_at))).all())
    for event in events:
        hours_before = reminder_due(
            event.window_closes_at, now, event.timezone, opens_at=event.window_opens_at
        )
        if hours_before is None:
            continue
        report.events += 1
        for person in await recipients(database, event.id):
            claim = await _claim(database, event, person, hours_before)
            if claim is None:
                report.already_sent += 1
                continue
            try:
                await email.send_template(
                    TEMPLATES,
                    TEMPLATE,
                    to=person.email,
                    **email_context(
                        event,
                        person,
                        hours_before,
                        policy=policy,
                        public_base_url=public_base_url,
                    ),
                )
            except EmailDeliveryError:
                await _release(database, claim)
                report.failed += 1
                continue
            except Exception:
                # Anything else (a template bug): not sent, so release the claim and fail the
                # job. Only a cancellation keeps the claim (whether the email left is unknown,
                # and twice is worse than never); ``surface_stuck_claims`` reports it.
                await _release(database, claim)
                raise
            await _mark_sent(database, claim, event, person, hours_before)
            report.sent += 1
            report.sent_to.append((person.user_id, hours_before))
    log.info(
        "event_close.reminders_checked",
        events=report.events,
        sent=report.sent,
        already_sent=report.already_sent,
        failed=report.failed,
    )
    if report.failed:
        raise ReminderDeliveryError(
            f"{report.failed} close reminder(s) could not be sent; they will be retried"
        )
    return report
