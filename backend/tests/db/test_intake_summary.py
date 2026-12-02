"""The intake summary (INT-04) and reminders (INT-05) on a real database, as the
least-privilege app role (E05.S3 T2, T4).

The story demo is ``test_demo_summary_flags_a_missing_username_and_the_reminder_reaches_mailpit``:
the summary flags a team whose builder has no GitHub username; the reminder job, queued and
run by the Procrastinate worker, sends the email, which arrives in a real Mailpit. The browser
version is ``frontend/e2e/intake-summary-demo.spec.ts``.
"""

from __future__ import annotations

import asyncio
import json
import os
import urllib.parse
import urllib.request
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake_summary.models import IntakeReminder
from pathcreators.domain.intake_summary.reminders import (
    ReminderDeliveryError,
    send_due_reminders,
)
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.integrations.email import (
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    InMemoryTransport,
)
from pathcreators.integrations.github import InMemoryGitHubClient
from pathcreators.jobs.registry import JobContext, install_jobs, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_intake_api import make_manager
from tests.db.test_teams_api import People, _db, accept, invite, make_event, ok, register, send

LEADER = "lena.leader@example.org"
MAYA = "maya@example.org"
DANIEL = "daniel@example.org"
BEA = "bea.builder@example.org"
SAM = "sam.manager@example.org"
STRANGER = "stranger@example.org"
MAILPIT_IMAGE = "axllent/mailpit:v1.34.0"


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    engine = create_async_engine(migrated_database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE procrastinate.procrastinate_jobs CASCADE"))
    await engine.dispose()
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        harness.app.state.github = InMemoryGitHubClient(["octo-pcdemo-x9", "daniel-pcdemo-x9"])
        yield harness


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def builder(auth: AuthHarness, person: AuthHarness, team_id: str, on: bool) -> None:
    me = (await ok(person, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(person, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": on})


async def answer(person: AuthHarness, team_id: str, **answers: Any) -> dict[str, Any]:
    result: dict[str, Any] = await ok(person, "PATCH", f"/api/intake/teams/{team_id}/me", answers)
    return result


async def coming(auth: AuthHarness, people: People, starts_in: timedelta) -> dict[str, str]:
    """An event starting in ``starts_in`` with two teams.

    Lamplight: Lena leads (a participant, done), Maya (a participant, hasn't started), Daniel
    (a builder on a Chromebook, no GitHub username). Beacon: Bea (a builder, all done, GitHub
    verified)."""
    event_id = await make_event(auth, starts_in=starts_in)
    lena = await people(LEADER)
    lamplight = (await register(lena, event_id))["id"]
    for email in (MAYA, DANIEL):
        token = await invite(auth, lena, lamplight, email)
        assert (await accept(await people(email), token)).status_code == 200
    await builder(auth, lena, lamplight, False)
    await builder(auth, await people(DANIEL), lamplight, True)
    await answer(lena, lamplight, skill_level="experienced", roles=["design"])
    daniel = await people(DANIEL)
    await answer(
        daniel, lamplight, skill_level="never_built", roles=["front_end"], device_os="chromebook"
    )
    bea = await people(BEA)
    beacon = (await register(bea, event_id, name="Beacon"))["id"]
    await builder(auth, bea, beacon, True)
    await answer(
        bea,
        beacon,
        skill_level="some_experience",
        roles=["back_end", "front_end"],
        device_os="macos-13-plus",
        github_username="octo-pcdemo-x9",
    )
    await people(SAM)
    await make_manager(auth, SAM, event_id)
    return {"event": event_id, "lamplight": lamplight, "beacon": beacon}


def counts(items: list[dict[str, Any]]) -> dict[str, int]:
    return {c["key"]: c["count"] for c in items}


# --- the summary (INT-04) ---------------------------------------------------------------------


async def test_the_summary_shows_the_mix_and_flags_who_needs_chasing(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=5))
    sam = await people(SAM)
    summary = await ok(sam, "GET", f"/api/intake-summary/events/{ids['event']}")

    totals = summary["totals"]
    assert (totals["members"], totals["builders"], totals["participants"]) == (4, 2, 2)
    assert totals["status"] == {"complete": 2, "in_progress": 1, "not_started": 1}
    assert counts(totals["skill"]) == {
        "never_built": 1,
        "some_experience": 1,
        "experienced": 1,
        "not_answered": 1,
    }
    assert counts(totals["roles"])["front_end"] == 2
    assert counts(totals["device_family"])["chromeos"] == 1
    assert counts(totals["device_family"])["macos"] == 1
    assert counts(totals["device_family"])["not_answered"] == 2
    assert counts(totals["device_support"]) == {
        "supported": 1,
        "unsupported": 1,
        "unknown": 0,
        "not_answered": 2,
    }
    assert totals["github"] == {"verified": 1, "unverified": 0, "missing": 1}
    assert totals["flagged_members"] == 2

    teams = {t["team_name"]: t for t in summary["teams"]}
    assert list(teams) == ["Beacon", "Lamplight"]
    assert teams["Beacon"]["flagged"] == []
    flagged = {m["display_name"]: m for m in teams["Lamplight"]["flagged"]}
    assert set(flagged) == {"Daniel", "Maya"}
    assert flagged["Daniel"]["flags"] == [
        "github_missing",
        "device_unsupported",
        "intake_incomplete",
    ]
    assert flagged["Daniel"]["missing"] == ["github_username"]
    assert flagged["Maya"]["flags"] == ["intake_incomplete"]
    assert summary["reminders"]["days_before"] == [7, 2]
    # T-5 now: the 2-day reminder is next.
    next_at = datetime.fromisoformat(summary["reminders"]["next_at"])
    starts = datetime.fromisoformat(summary["event_starts_at"])
    assert next_at == starts - timedelta(days=2)
    # Nothing private: no support needs, addresses or usernames.
    raw = json.dumps(summary)
    assert "@example.org" not in raw
    assert "octo-pcdemo-x9" not in raw

    team = await ok(sam, "GET", f"/api/intake-summary/teams/{ids['lamplight']}")
    assert team["mix"]["github"]["missing"] == 1
    assert [m["display_name"] for m in team["flagged"]] == ["Maya", "Daniel"]


async def test_only_the_events_managers_and_admins_see_it(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    for email in (LEADER, DANIEL, STRANGER):
        person = await people(email)
        response = await send(person, "GET", f"/api/intake-summary/events/{ids['event']}")
        assert response.status_code == 403, email
        response = await send(person, "GET", f"/api/intake-summary/teams/{ids['lamplight']}")
        assert response.status_code == 404, email
    admin = await people("ada.admin@example.org")
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "INSERT INTO role_grants (id, user_id, role) SELECT gen_random_uuid(), id, "
                "'admin' FROM users WHERE email = 'ada.admin@example.org'"
            )
        )
        await db.commit()
    assert (await send(admin, "GET", f"/api/intake-summary/events/{ids['event']}")).is_success
    missing = uuid.uuid4()
    sam = await people(SAM)
    assert (await send(sam, "GET", f"/api/intake-summary/teams/{missing}")).status_code == 404
    assert (await send(admin, "GET", f"/api/intake-summary/events/{missing}")).status_code == 404
    assert (await auth.client.get(f"/api/intake-summary/events/{ids['event']}")).status_code == 401


async def test_withdrawn_teams_are_not_counted(auth: AuthHarness, people: People) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    await ok(await people(BEA), "POST", f"/api/teams/{ids['beacon']}/withdraw")
    summary = await ok(await people(SAM), "GET", f"/api/intake-summary/events/{ids['event']}")
    assert [t["team_name"] for t in summary["teams"]] == ["Lamplight"]
    assert summary["totals"]["members"] == 3


# --- reminders (INT-05) -----------------------------------------------------------------------


class FlakyTransport(InMemoryTransport):
    def __init__(self, fail_for: set[str]) -> None:
        super().__init__()
        self.fail_for = fail_for

    async def send(self, message: EmailMessage) -> None:
        if message.to in self.fail_for:
            raise EmailDeliveryError("the mail server said no")
        await super().send(message)


async def remind(
    auth: AuthHarness,
    transport: InMemoryTransport,
    now: datetime,
    event: str,
    **settings: Any,
) -> int:
    """The reminder run, for this test's own ``event`` only (other tests' events, left in the
    shared database, may fall in the same window)."""
    report = await send_due_reminders(
        await _db(auth),
        email=EmailService(transport),
        matrix=device_matrix(),
        settings=IntakeReminderSettings(**settings),
        public_base_url="https://pathcreators.example",
        now=now,
        event_id=uuid.UUID(event),
    )
    return report.sent


async def event_start(auth: AuthHarness, event_id: str) -> datetime:
    async with (await _db(auth)).session() as db:
        starts = await db.scalar(
            text("SELECT starts_at FROM events WHERE id = :id"), {"id": uuid.UUID(event_id)}
        )
    assert isinstance(starts, datetime)
    return starts


async def test_reminders_go_out_at_t7_and_t2_once_each_calling_out_the_username(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    starts = await event_start(auth, ids["event"])
    mail = InMemoryTransport()

    assert await remind(auth, mail, starts - timedelta(days=8), ids["event"]) == 0, "too early"
    assert await remind(auth, mail, starts - timedelta(days=6, hours=23), ids["event"]) == 2
    assert sorted(m.to for m in mail.outbox) == [DANIEL, MAYA]
    daniel = mail.messages_to(DANIEL)[0]
    assert daniel.subject == "Add your GitHub username before Build Night Beirut"
    assert "Your GitHub username is still missing" in daniel.text
    assert f"/teams/{ids['lamplight']}/intake?step=github" in daniel.text
    assert "github.com/signup" in (daniel.html or "")
    maya = mail.messages_to(MAYA)[0]
    assert maya.subject == "A few answers left before Build Night Beirut"
    assert "your experience, what you'd like to work on" in maya.text
    assert "GitHub" not in maya.text

    # Idempotent: the hourly run sends nothing new until T-2.
    assert await remind(auth, mail, starts - timedelta(days=6), ids["event"]) == 0
    assert await remind(auth, mail, starts - timedelta(days=3), ids["event"]) == 0
    # Daniel adds his username before T-2: only Maya is still reminded.
    await answer(await people(DANIEL), ids["lamplight"], github_username="daniel-pcdemo-x9")
    assert await remind(auth, mail, starts - timedelta(days=1, hours=23), ids["event"]) == 1
    assert [m.to for m in mail.outbox[2:]] == [MAYA]
    assert await remind(auth, mail, starts - timedelta(hours=1), ids["event"]) == 0
    assert await remind(auth, mail, starts + timedelta(hours=1), ids["event"]) == 0, (
        "the event has started"
    )

    async with (await _db(auth)).session() as db:
        mine = uuid.UUID(ids["event"])
        rows = (
            await db.scalars(select(IntakeReminder).where(IntakeReminder.event_id == mine))
        ).all()
        audits = (
            await db.execute(
                text(
                    "SELECT actor_name, details FROM audit_events "
                    "WHERE action = 'intake.reminder_sent' AND event_id = :e ORDER BY seq"
                ),
                {"e": mine},
            )
        ).all()
    assert sorted((r.days_before, r.status) for r in rows) == [
        (2, "sent"),
        (7, "sent"),
        (7, "sent"),
    ]
    assert [a.actor_name for a in audits] == ["reminders"] * 3
    assert {a.details["github"] for a in audits} == {"missing", "ok"}
    assert "@" not in json.dumps([a.details for a in audits])


async def test_a_missed_reminder_is_sent_late_but_never_two_at_once(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    starts = await event_start(auth, ids["event"])
    mail = InMemoryTransport()
    # The worker was down from T-8 to T-1: only the 2-day reminder goes.
    assert await remind(auth, mail, starts - timedelta(days=1), ids["event"]) == 2
    assert await remind(auth, mail, starts - timedelta(hours=20), ids["event"]) == 0
    # Configurable: a T-10 reminder on top.
    assert (
        await remind(
            auth,
            mail,
            starts - timedelta(hours=19),
            ids["event"],
            intake_reminder_days_before=[10, 2],
        )
        == 0
    )
    other = await coming_again(auth, people)
    assert (
        await remind(
            auth,
            mail,
            (await event_start(auth, other)) - timedelta(days=9),
            other,
            intake_reminder_days_before=[10, 2],
        )
        == 2
    )
    assert (
        await remind(
            auth, mail, starts - timedelta(hours=1), ids["event"], intake_reminders_enabled=False
        )
        == 0
    )


async def coming_again(auth: AuthHarness, people: People) -> str:
    """A second event, with one builder who hasn't started and one leader who has."""
    event_id = await make_event(auth, starts_in=timedelta(days=15), name="Build Night Amman")
    leader = await people("lou.leader@example.org")
    team = (await register(leader, event_id, name="Ember"))["id"]
    token = await invite(auth, leader, team, "ben@example.org")
    assert (await accept(await people("ben@example.org"), token)).status_code == 200
    await builder(auth, await people("ben@example.org"), team, True)
    return event_id


async def test_a_failed_email_is_retried_and_the_others_are_not_resent(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    starts = await event_start(auth, ids["event"])
    flaky = FlakyTransport({DANIEL})
    with pytest.raises(ReminderDeliveryError):
        await remind(auth, flaky, starts - timedelta(days=6), ids["event"])
    assert [m.to for m in flaky.outbox] == [MAYA]
    flaky.fail_for.clear()
    assert await remind(auth, flaky, starts - timedelta(days=6), ids["event"]) == 1
    assert [m.to for m in flaky.outbox] == [MAYA, DANIEL]


# --- the demo ---------------------------------------------------------------------------------


@pytest.fixture
def mailpit() -> Iterator[tuple[int, str]]:
    """A real Mailpit, like the compose stack's: (SMTP port, web/API URL), on 127.0.0.1."""
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.wait_strategies import LogMessageWaitStrategy

    container = DockerContainer(MAILPIT_IMAGE)
    container.with_name(f"pc-test-mailpit-{uuid.uuid4().hex[:8]}")
    container.with_env("MP_DISABLE_VERSION_CHECK", "true")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    container.with_exposed_ports(1025, 8025)
    container.ports["1025"] = ("127.0.0.1", None)  # type: ignore[assignment]
    container.ports["8025"] = ("127.0.0.1", None)  # type: ignore[assignment]
    container.waiting_for(LogMessageWaitStrategy("accessible via").with_startup_timeout(30))
    with container:
        smtp = int(container.get_exposed_port(1025))
        web = f"http://127.0.0.1:{container.get_exposed_port(8025)}"
        yield smtp, web


def _get_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - our own container
        return json.load(response)


async def mailpit_messages(web: str, to: str) -> list[dict[str, Any]]:
    query = urllib.parse.quote(f'to:"{to}"')
    body: dict[str, Any] = await asyncio.to_thread(_get_json, f"{web}/api/v1/search?query={query}")
    messages: list[dict[str, Any]] = body["messages"]
    return messages


async def test_demo_summary_flags_a_missing_username_and_the_reminder_reaches_mailpit(
    auth: AuthHarness,
    people: People,
    app_database_url: str,
    mailpit: tuple[int, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await coming(auth, people, timedelta(days=5))

    # 1. The summary flags the team whose builder has no GitHub username.
    sam = await people(SAM)
    summary = await ok(sam, "GET", f"/api/intake-summary/events/{ids['event']}")
    lamplight = next(t for t in summary["teams"] if t["team_name"] == "Lamplight")
    assert lamplight["mix"]["github"]["missing"] == 1
    assert any("github_missing" in m["flags"] for m in lamplight["flagged"])

    # 2. The worker runs the reminder job, sending through SMTP to Mailpit.
    smtp_port, web = mailpit
    monkeypatch.setenv("PATHCREATORS_EMAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("PATHCREATORS_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("PATHCREATORS_SMTP_PORT", str(smtp_port))
    get_settings.cache_clear()
    load_jobs()
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    runner = ProcrastinateRunner.for_database(
        app_database_url, application_name="pytest-worker", pool_size=3
    )
    install_jobs(runner, JobContext(database, runner))
    try:
        await runner.open()
        await runner.defer("intake.reminders", {"event_id": ids["event"]})
        await runner.run_until_idle()
    finally:
        await runner.close()
        await database.dispose()

    # 3. The email is in Mailpit, calling out the username.
    messages = await mailpit_messages(web, DANIEL)
    assert [m["Subject"] for m in messages] == [
        "Add your GitHub username before Build Night Beirut"
    ]
    body = await asyncio.to_thread(_get_json, f"{web}/api/v1/message/{messages[0]['ID']}")
    assert "Your GitHub username is still missing" in body["Text"]
    assert [m["Subject"] for m in await mailpit_messages(web, MAYA)] == [
        "A few answers left before Build Night Beirut"
    ]
    assert await mailpit_messages(web, LEADER) == []


class BrokenTransport(InMemoryTransport):
    """Not a delivery error: something unexpected (a bug) while sending."""

    async def send(self, message: EmailMessage) -> None:
        raise ValueError("a template bug")


async def test_any_error_while_sending_releases_the_claim(
    auth: AuthHarness, people: People
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    starts = await event_start(auth, ids["event"])
    with pytest.raises(ValueError, match="template bug"):
        await remind(auth, BrokenTransport(), starts - timedelta(days=6), ids["event"])
    async with (await _db(auth)).session() as db:
        assert (
            await db.scalars(
                select(IntakeReminder).where(IntakeReminder.event_id == uuid.UUID(ids["event"]))
            )
        ).all() == []
    mail = InMemoryTransport()
    assert await remind(auth, mail, starts - timedelta(days=6), ids["event"]) == 2


async def test_claims_stuck_in_sending_are_surfaced_not_resent(
    auth: AuthHarness, people: People, caplog: pytest.LogCaptureFixture
) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    starts = await event_start(auth, ids["event"])
    async with (await _db(auth)).session() as db:
        daniel = await db.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": DANIEL})
        # A worker stopped between claiming and confirming, an hour ago.
        await db.execute(
            text(
                "INSERT INTO intake_reminders (event_id, team_id, user_id, days_before, status,"
                " created_at) VALUES (:ev, :t, :u, 7, 'sending', now() - interval '1 hour')"
            ),
            {"ev": uuid.UUID(ids["event"]), "t": uuid.UUID(ids["lamplight"]), "u": daniel},
        )
        await db.commit()
    mail = InMemoryTransport()
    report = await send_due_reminders(
        await _db(auth),
        email=EmailService(mail),
        matrix=device_matrix(),
        settings=IntakeReminderSettings(),
        public_base_url="https://pathcreators.example",
        now=starts - timedelta(days=6),
    )
    assert report.stuck == 1
    assert [m.to for m in mail.outbox] == [MAYA], "Daniel's stuck reminder is not resent"
    assert "intake.reminder_stuck" in caplog.text
    from prometheus_client import REGISTRY

    assert REGISTRY.get_sample_value("pathcreators_intake_reminders_stuck") == 1


async def test_a_manager_of_another_event_is_refused(auth: AuthHarness, people: People) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    other_event = await make_event(auth, name="Build Night Amman")
    olga = await people("olga.manager@example.org")
    await make_manager(auth, "olga.manager@example.org", other_event)
    assert (await send(olga, "GET", f"/api/intake-summary/events/{other_event}")).is_success
    response = await send(olga, "GET", f"/api/intake-summary/events/{ids['event']}")
    assert response.status_code == 403
    response = await send(olga, "GET", f"/api/intake-summary/teams/{ids['lamplight']}")
    assert response.status_code == 404


async def test_support_needs_alone_are_not_started(auth: AuthHarness, people: People) -> None:
    ids = await coming(auth, people, timedelta(days=20))
    await answer(await people(MAYA), ids["lamplight"], needs="I need step-free access.")
    summary = await ok(await people(SAM), "GET", f"/api/intake-summary/events/{ids['event']}")
    assert summary["totals"]["status"] == {"complete": 2, "in_progress": 1, "not_started": 1}
    lamplight = next(t for t in summary["teams"] if t["team_name"] == "Lamplight")
    maya = next(m for m in lamplight["flagged"] if m["display_name"] == "Maya")
    assert maya["status"] == "not_started"
    assert "step-free" not in json.dumps(summary)
