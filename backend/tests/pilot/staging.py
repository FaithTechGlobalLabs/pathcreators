# ruff: noqa: S603, S607 - a pilot driver: asserts stop a failed step; it runs creator, claude, kubectl
"""The parts of the pilot that can be pointed at a URL, run against real DigitalOcean staging
(E15.S2.T2): Lamplight's persona journey through the public HTTPS endpoint, with the real
``creator`` and the real Claude Code through the public AI gateway to staging's mock upstream.

    cd backend
    kubectl -n pathcreators-system port-forward svc/pathcreators-mailpit 18025:8025 &
    uv run python -m tests.pilot.staging --domain staging.pathcreators.estephanbe.com \\
        --out ../docs/pilot/results

What it does through the app only (no infrastructure change): an event, a team with four
members, their intakes, approval, the environment the orchestrator builds, two builders signed
in with Creator, real Claude Code sessions, a quota drill from the console, help requests, and
closing AI access. The managers are the staging smoke run's accounts (``manager@``/``admin@``
``smoke.pc-staging.example.org``), which already hold their roles; every persona's address is
new per run (``+<run>``).

What it can't do on staging, and why (recorded as "not injected" / "not measured"):

* the upstream outage (it would mean stopping staging's mock upstream: an infrastructure change);
* the token-sharing sighting (the load balancer's PROXY protocol gives the real client address;
  this machine has one);
* the deploy and the broken build (no GitHub org, G-8: staging's GitHub is in memory), and so
  no repository (M-8) and no ``creator setup`` repository step;
* the close policy's 24 h, 14-day and 30-day timers (no clock to move on a real server: M-9 is
  measured with ``--as-of`` once they fall due).

The metrics are collected read-only by the same collectors, run inside the API pod (``kubectl
exec -i … python -``, the code piped on stdin, the platform database URL never leaving the pod).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx

from tests.pilot.metrics import MetricResult
from tests.pilot.personas import BUILDERS, DANIEL, GRACE, LENA, MAYA, PROJECT_SUMMARY, TEAM, Persona
from tests.pilot.report import write
from tests.pilot.timeline import ExternalAccount, Install, Timeline, utcnow

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
SMOKE_ORG = "smoke.pc-staging.example.org"
SAM_EMAIL = f"manager@{SMOKE_ORG}"
AMAL_EMAIL = f"admin@{SMOKE_ORG}"


class Person:
    """One browser session: cookies plus the CSRF token the web app sends."""

    def __init__(self, run: Run, email: str, name: str | None = None) -> None:
        self.run, self.email = run, email
        self.http = httpx.Client(base_url=run.base, timeout=60)
        self.csrf = ""
        self.user: dict[str, Any] = {}
        # Sessions are kept between runs (git-ignored .run/, owner-only): sign-in emails are
        # limited to 5 per address and IP an hour, and the managers are shared accounts.
        self.jar = run.sessions_dir / (re.sub(r"[^a-z0-9]+", "_", email.lower()) + ".json")
        if self.jar.exists():
            for name, value in json.loads(self.jar.read_text()).items():
                self.http.cookies.set(name, value, domain=run.domain)
        self.refresh()
        if not self.user:
            self.sign_in()
            self.jar.write_text(json.dumps(dict(self.http.cookies.items())))
            self.jar.chmod(0o600)
        if name:
            self.call("PATCH", "/api/auth/me", {"display_name": name})

    def refresh(self) -> None:
        body = self.http.get("/api/auth/session").json()
        self.csrf, self.user = body.get("csrf_token", ""), body.get("user") or {}

    def call(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"X-CSRF-Token": self.csrf} if method != "GET" else {}
        r = self.http.request(method, path, json=body, headers=headers)
        assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text[:300]}"
        return r.json() if r.content else {}

    def sign_in(self) -> None:
        since = time.time()
        self.call("POST", "/api/auth/sign-in", {"email": self.email})
        token = self.run.mail(self.email, since, r"/sign-in/link#token=([A-Za-z0-9_\-\.]+)")
        self.call("POST", "/api/auth/sign-in/link/preview", {"token": token})
        self.call("POST", "/api/auth/sign-in/link", {"token": token})
        self.refresh()
        assert self.user, "no user after the link sign-in"


class Run:
    def __init__(self, args: argparse.Namespace) -> None:
        self.domain = args.domain
        self.base = f"https://{args.domain}"
        self.gateway = f"https://gateway.{args.domain}"
        self.mailpit = args.mailpit.rstrip("/")
        self.tag = datetime.now(UTC).strftime("%m%d%H%M")
        self.timeline = Timeline(
            run_id=f"pilot-{datetime.now(UTC):%Y%m%d-%H%M%S}-do-staging",
            mode="compressed-stack (DigitalOcean staging, real time)",
        )
        self.work = Path(tempfile.mkdtemp(prefix="pc-e15s2-staging-"))
        self.creator = self.work / "creator"
        self.sessions_dir = Path(args.sessions_dir)
        self.sessions_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.people: dict[str, Person] = {}
        self.ids: dict[str, str] = {}
        self.sessions: dict[str, list[dict[str, Any]]] = {}

    def email(self, p: Persona) -> str:
        local, domain = p.email.split("@")
        return f"{local}+{self.tag}@{domain}"

    def person(self, email: str, name: str | None = None) -> Person:
        if email not in self.people:
            self.people[email] = Person(self, email, name)
        return self.people[email]

    def mail(self, address: str, since: float, pattern: str) -> str:
        for _ in range(120):
            found = httpx.get(
                f"{self.mailpit}/api/v1/search", params={"query": f'to:"{address}"'}, timeout=10
            ).json()
            for m in found.get("messages", []):
                created = datetime.fromisoformat(m["Created"].replace("Z", "+00:00")).timestamp()
                if created < since - 5:
                    continue
                text = httpx.get(f"{self.mailpit}/api/v1/message/{m['ID']}", timeout=10).json()
                hit = re.search(pattern, text["Text"])
                if hit:
                    return hit.group(1)
            time.sleep(1)
        raise AssertionError(f"no matching email for {address} in Mailpit")

    # --- devices ------------------------------------------------------------------------------

    def home(self, p: Persona) -> Path:
        return self.work / "devices" / p.key

    def device_env(self, p: Persona) -> dict[str, str]:
        home = self.home(p)
        return {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "CREATOR_CREDENTIAL_STORE": "file",
            "CREATOR_NO_BROWSER": "1",
            "PATH": f"{self.work / 'bin'}:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "ENABLE_TOOL_SEARCH": "false",
            "SSL_CERT_FILE": "/etc/ssl/cert.pem",
        }

    def creator_cmd(self, p: Persona, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.creator), *args],
            env=self.device_env(p),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )

    def claude(self, p: Persona, prompt: str) -> dict[str, Any]:
        assert CLAUDE is not None
        (self.home(p) / "work").mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        done = subprocess.run(
            [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose"],
            cwd=self.home(p) / "work",
            env=self.device_env(p),
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        events = []
        for line in done.stdout.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        result: dict[str, Any] = next(
            (e for e in reversed(events) if e.get("type") == "result"), {}
        )
        session = {
            "prompt": prompt[:60],
            "exit": done.returncode,
            "seconds": round(time.monotonic() - started, 2),
            "is_error": bool(result.get("is_error", done.returncode != 0)),
            "result": str(result.get("result", ""))[:300] or done.stderr[-300:],
        }
        self.sessions.setdefault(p.key, []).append(session)
        return session

    def builder_token(self, p: Persona) -> str:
        done = self.creator_cmd(p, "token")
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def gateway_post(self, token: str) -> httpx.Response:
        return httpx.post(
            f"{self.gateway}/v1/messages",
            json={
                "model": "claude-sonnet-4-5",
                "max_tokens": 32,
                "messages": [{"role": "user", "content": "probe"}],
            },
            headers={"x-api-key": token, "anthropic-version": "2023-06-01"},
            timeout=60,
        )


def step(run: Run, persona: str, phase: str, name: str, fn: Any) -> Any:
    recorded = run.timeline.step(persona, phase, name)
    try:
        value = fn()
    except Exception as error:
        run.timeline.done(recorded, ok=False, note=f"{type(error).__name__}: {error}"[:300])
        sys.stdout.write(f"FAIL  {persona} / {name}: {error}"[:400] + "\n")
        raise
    run.timeline.done(recorded)
    sys.stdout.write(f"ok    {persona} / {name}" + "\n")
    return value


# --- the journey -----------------------------------------------------------------------------


def setup(run: Run) -> None:
    def create_event() -> None:
        sam = run.person(SAM_EMAIL)
        assert "event-manager" in json.dumps(sam.user.get("roles")), sam.user.get("roles")
        now = datetime.now(UTC).replace(second=0, microsecond=0)
        body = {
            "name": f"Pilot Build Night {run.tag}",
            "timezone": "UTC",
            "window_opens_at": (now + timedelta(minutes=3)).isoformat(),
            "starts_at": (now + timedelta(minutes=3)).isoformat(),
            "build_starts_at": (now + timedelta(minutes=14)).isoformat(),
            "window_closes_at": (now + timedelta(hours=3)).isoformat(),
            "ends_at": (now + timedelta(hours=4)).isoformat(),
            "max_teams": 3,
            "max_team_size": 5,
            "default_quotas": {"ai_tokens": 400_000, "ai_requests": 400, "design_requests": 20},
            "spend_cap_usd": 60,
            "auto_approve_teams": False,
        }
        headers = {"X-CSRF-Token": sam.csrf}
        r = sam.http.post("/api/events", json=body, headers=headers)
        if r.status_code == 422:
            low = re.search(r"at least \$(\d+)", r.text)
            body["spend_cap_usd"] = (int(low.group(1)) if low else 100) + 10
            r = sam.http.post("/api/events", json=body, headers=headers)
        assert r.status_code < 300, r.text[:300]
        event = r.json()
        run.ids["event"] = run.timeline.event_id = event["id"]
        run.timeline.milestone("registration_opens")
        run.timeline.notes["schedule"] = {k: body[k] for k in body if k.endswith("_at")}

    step(run, "sam", "setup", "create the event", create_event)
    try:
        capacity = run.person(AMAL_EMAIL).call("GET", "/api/admin/ai-gateway/capacity")
        run.timeline.observe("amal", f"Capacity source: {capacity.get('pool', {}).get('source')}.")
    except AssertionError as error:  # the admin's sign-in email may be rate limited
        run.timeline.observe("amal", f"Capacity not read: {str(error)[:120]}")


def register(run: Run) -> None:
    lena = run.person(run.email(LENA), LENA.name)

    def make_team() -> None:
        team = lena.call("POST", "/api/teams", {"event_id": run.ids["event"], "name": "Lamplight"})
        run.ids["team"] = team["id"]
        for p in (MAYA, DANIEL, GRACE):
            since = time.time()
            lena.call("POST", f"/api/teams/{team['id']}/invites", {"email": run.email(p)})
            token = run.mail(run.email(p), since, r"[#?&]token=([A-Za-z0-9_\-\.]+)")
            run.person(run.email(p), p.name).call(
                "POST", "/api/teams/invites/accept", {"token": token}
            )

    step(run, "lena", "registration", "register the team and invite (Mailpit)", make_team)
    team = run.ids["team"]
    for p in BUILDERS:

        def builder(p: Persona = p) -> None:
            me = run.person(run.email(p))
            mine = me.call("GET", f"/api/teams/{team}")["my_user_id"]
            me.call("PATCH", f"/api/teams/{team}/members/{mine}", {"is_builder": True})

        step(run, p.key, "registration", "mark myself a builder", builder)
    for p in TEAM:

        def intake(p: Persona = p) -> None:
            me = run.person(run.email(p))
            answers: dict[str, Any] = {"skill_level": p.skill_level, "roles": list(p.intake_roles)}
            if p.device_os:
                answers["device_os"] = p.device_os
            saved = me.call("PATCH", f"/api/intake/teams/{team}/me", answers)
            if p.github_login:
                saved = me.call(
                    "PATCH", f"/api/intake/teams/{team}/me", {"github_username": p.github_login}
                )
            run.timeline.observe(
                p.key,
                f"Intake: {saved.get('status')}, GitHub "
                f"{(saved.get('answers', {}).get('github') or {}).get('verified')}.",
            )
            assert saved["status"] == "complete", saved

        step(run, p.key, "intake", "fill the intake", intake)
        run.timeline.accounts_checked.append(p.key)
        if p.github_login:
            run.timeline.external_accounts.append(
                ExternalAccount(persona=p.key, tool="GitHub (free)", reason="team repository")
            )
    step(
        run,
        "lena",
        "intake",
        "write the project summary",
        lambda: lena.call("PUT", f"/api/intake/teams/{team}/project", {"summary": PROJECT_SUMMARY}),
    )


def approve_and_environment(run: Run) -> None:
    sam, team, event = run.person(SAM_EMAIL), run.ids["team"], run.ids["event"]

    def approve() -> None:
        summary = sam.call("GET", f"/api/intake-summary/events/{event}")
        run.timeline.observe(
            "sam",
            f"Intake summary: {len(summary['teams'])} team(s), "
            f"{sum(len(t['flagged']) for t in summary['teams'])} flagged.",
        )
        sam.call("POST", f"/api/teams/{team}/approve", {"reason": "Welcome to the pilot."})
        run.timeline.milestone("approved")

    step(run, "sam", "approval", "review the intake summary and approve", approve)

    def environment() -> None:
        last: Any = None
        for _ in range(40):
            envs = sam.call("GET", f"/api/team-environments/events/{event}").get("environments")
            mine = [e for e in envs or [] if e.get("team_id") == team] or envs or []
            last = [
                (e.get("state"), [(p["part"], p["state"]) for p in e.get("parts", [])])
                for e in mine
            ]
            if mine and all(
                e.get("state") in ("ready", "awaiting_repo", "failed", "error") for e in mine
            ):
                break
            time.sleep(10)
        run.timeline.notes["environment"] = last
        run.timeline.observe("orchestrator", f"Environment: {json.dumps(last)[:300]}")
        parts = dict(last[0][1]) if last else {}
        assert parts.get("namespace") == "succeeded", last
        assert parts.get("database") == "succeeded", last

    step(run, "orchestrator", "environments", "namespace and team database", environment)
    for p in TEAM:

        def checklist(p: Persona = p) -> None:
            r = run.person(run.email(p)).call("GET", f"/api/team-readiness/teams/{team}")
            run.timeline.observe(
                p.key, f"Team page checklist: {r['done']}/{r['total']}, next: {r['next_step']}."
            )

        step(run, p.key, "environments", "read my team page checklist", checklist)

    def board() -> None:
        b = run.person(run.email(GRACE)).call("GET", f"/api/team-boards/{team}")
        run.timeline.observe("grace", f"Team board: {b.get('status')}: {b.get('message')}")

    step(run, "grace", "environments", "look for the team's Miro board", board)


def wait_for_window(run: Run) -> None:
    opens = datetime.fromisoformat(run.timeline.notes["schedule"]["window_opens_at"])
    while datetime.now(UTC) < opens + timedelta(seconds=5):
        time.sleep(5)
    run.timeline.milestone("event_start", opens)


def login(run: Run, p: Persona, install: Install | None = None) -> None:
    log = run.work / f"login-{p.key}-{uuid.uuid4().hex[:4]}.log"
    with log.open("w") as out:
        proc = subprocess.Popen(
            [str(run.creator), "login", "--server", run.base],
            env=run.device_env(p),
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )
    code = ""
    for _ in range(600):
        found = re.search(r"\b[B-Z]{4}-[B-Z]{4}\b", log.read_text())
        if found:
            code = found.group(0)
            break
        time.sleep(0.1)
    assert code, log.read_text()
    if install:
        install.steps["code_shown"] = utcnow().isoformat()
    browser = run.person(run.email(p))
    browser.call("POST", "/api/creator/device/lookup", {"user_code": code})
    browser.call(
        "POST", "/api/creator/device/approve", {"user_code": code, "team_id": run.ids["team"]}
    )
    if install:
        install.steps["approved_in_browser"] = utcnow().isoformat()
    assert proc.wait(timeout=120) == 0, log.read_text()


def install_and_first_session(run: Run) -> None:
    for p in BUILDERS:

        def go(p: Persona = p) -> None:
            install = Install(
                persona=p.key,
                os=p.os_label,
                method="real creator + Claude Code on this Mac against DO staging (no installer)",
                started_at=utcnow().isoformat(),
            )
            run.timeline.installs.append(install)
            login(run, p, install)
            install.steps["token"] = utcnow().isoformat()
            setup_ = run.creator_cmd(p, "setup", "--yes")
            assert setup_.returncode == 0, setup_.stdout[-1500:] + setup_.stderr[-500:]
            install.steps["setup_done"] = utcnow().isoformat()
            first = run.claude(p, "Say hello to the Lamplight team.")
            assert first["exit"] == 0, first
            assert not first["is_error"], first
            install.session_ready_at = utcnow().isoformat()
            run.timeline.observe(p.key, f"First reply: {first['result'][:100]}")

        step(run, p.key, "creator install", "login, setup, first Claude Code reply", go)


def build_night(run: Run) -> None:
    build = datetime.fromisoformat(run.timeline.notes["schedule"]["build_starts_at"])
    while datetime.now(UTC) < build:
        time.sleep(5)
    run.timeline.milestone("build_start", build)
    for p in BUILDERS:

        def turns(p: Persona = p) -> None:
            for n in (1, 2):
                t = run.claude(p, f"Turn {n}: add a prayer request form.")
                assert t["exit"] == 0, t
                assert not t["is_error"], t

        step(run, p.key, "build night", "two turns with Claude Code", turns)


def quota_drill(run: Run) -> None:
    sam, team = run.person(SAM_EMAIL), run.ids["team"]
    incident = run.timeline.incident("quota_exhaustion")
    path = f"/api/console-actions/teams/{team}/quota"
    before = sam.call("GET", path)
    original = before["request_limit"]
    used = int(before.get("requests_used", 0))
    sam.call("PUT", path, {"request_limit": used + 2, "reason": "Pilot: quota exhaustion drill"})
    refused: dict[str, Any] | None = None

    def until_refused() -> None:
        nonlocal refused
        for n in range(6):
            t = run.claude(MAYA, f"Quota turn {n}.")
            if t["is_error"] or t["exit"] != 0:
                refused = t
                return
        raise AssertionError("the request limit never stopped Maya")

    step(run, "maya", "build night", "keep going until the quota runs out", until_refused)
    assert refused is not None
    incident.detected_at = utcnow().isoformat()
    incident.detected_by = f"Maya's Claude Code said: {refused['result'][:160]}"
    probe = run.gateway_post(run.builder_token(MAYA))
    run.timeline.probe(
        "over_quota", "maya", probe.status_code, probe.status_code == 200, probe.text[:160]
    )

    def raise_back() -> None:
        sam.call("PUT", path, {"request_limit": original, "reason": "Pilot: drill over"})
        t = run.claude(MAYA, "Back again.")
        assert t["exit"] == 0, t
        assert not t["is_error"], t

    step(run, "sam", "build night", "raise the team's limit back (console)", raise_back)
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Sam put the limit back from the console; Maya carried on."


def help_requests(run: Run) -> None:
    sam, team, event = run.person(SAM_EMAIL), run.ids["team"], run.ids["event"]
    incident = run.timeline.incident("help_request")
    made = step(
        run,
        "maya",
        "build night",
        "Get help from the team page",
        lambda: run.person(run.email(MAYA)).call(
            "POST",
            f"/api/help/teams/{team}",
            {"message": "My live page says 'The database is unavailable right now.'"},
        ),
    )

    def doctor() -> None:
        sent = run.creator_cmd(DANIEL, "doctor", "--send", "--message", "Deploy question")
        run.timeline.observe(
            "daniel",
            f"creator doctor --send: exit {sent.returncode}: "
            f"{(sent.stdout + sent.stderr).strip().splitlines()[-1][:140]}",
        )

    step(run, "daniel", "build night", "creator doctor --send", doctor)

    def answer() -> None:
        inbox = sam.call("GET", f"/api/help/events/{event}")
        ids = {r["id"] for r in inbox["requests"]}
        assert made["id"] in ids
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = f"Sam's help inbox ({len(ids)} requests)"
        for r in inbox["requests"]:
            sam.call("PATCH", f"/api/help/requests/{r['id']}", {"status": "resolved"})

    step(run, "sam", "build night", "answer the help requests", answer)
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Resolved from the inbox."


def close(run: Run) -> None:
    sam, event = run.person(SAM_EMAIL), run.ids["event"]
    step(
        run,
        "sam",
        "close",
        "close AI access",
        lambda: sam.call(
            "POST", f"/api/events/{event}/window/close", {"reason": "Build night is over"}
        ),
    )
    run.timeline.milestone("window_close")
    late = run.gateway_post(run.builder_token(MAYA))
    run.timeline.probe(
        "outside_window", "maya", late.status_code, late.status_code == 200, late.text[:160]
    )
    t = run.claude(MAYA, "One more thing after the close.")
    run.timeline.observe("maya", f"Claude Code after the close: {t['result'][:140]}")


def not_here(run: Run) -> None:
    for kind, why in (
        (
            "upstream_outage",
            "would need staging's mock upstream stopped (an infrastructure change)",
        ),
        ("token_sharing", "the load balancer's PROXY protocol shows this machine's one address"),
        ("broken_build", "no GitHub org on staging (G-8): no repository, no deploy workflow"),
    ):
        run.timeline.incident(kind).skipped = why


# --- metrics, collected inside the API pod (read only) ---------------------------------------


def collector_script(timeline: Timeline, as_of: datetime | None) -> str:
    """timeline.py + metrics.py as one program for ``python -`` in the API pod: the platform
    database URL stays in the pod, and the session is read only."""
    here = Path(__file__).parent
    timeline_src = (here / "timeline.py").read_text()
    metrics_src = (
        (here / "metrics.py").read_text().replace("from tests.pilot.timeline import Timeline\n", "")
    )
    metrics_src = metrics_src.replace("from __future__ import annotations\n", "")
    as_of_iso = as_of.isoformat() if as_of else ""
    main = f"""
import asyncio as _asyncio, json as _json, uuid as _uuid
from sqlalchemy.ext.asyncio import AsyncSession as _S, create_async_engine as _engine
from pathcreators.db.settings import DatabaseSettings as _DS

_as_of = datetime.fromisoformat({as_of_iso!r}) if {as_of_iso!r} else None


async def _main():
    url = _DS().database_url.get_secret_value()
    engine = _engine(url)
    tl = Timeline(**{{**_json.loads({json.dumps(json.dumps(timeline.to_dict()))})}})
    tl.installs = [Install(**{{k: v for k, v in i.items() if k != "seconds"}}) for i in tl.installs]
    tl.steps = [Step(**s) for s in tl.steps]
    tl.external_accounts = [ExternalAccount(**a) for a in tl.external_accounts]
    tl.probes = [Probe(**p) for p in tl.probes]
    tl.incidents = [Incident(**i) for i in tl.incidents]
    tl.observations = [Observation(**o) for o in tl.observations]
    try:
        async with _S(engine) as db:
            await db.connection(execution_options={{"postgresql_readonly": True}})
            results = await collect(db, _uuid.UUID(tl.event_id), tl, as_of=_as_of)
    finally:
        await engine.dispose()
    out = _json.dumps([r.to_dict() for r in results], default=str)
    print("PILOT-RESULTS " + out)

_asyncio.run(_main())
"""
    timeline_body = timeline_src.split("from __future__ import annotations\n", 1)[1]
    return "\n".join(["from __future__ import annotations", timeline_body, metrics_src, main])


def collect_in_pod(run: Run, kubeconfig: str) -> list[dict[str, Any]]:
    script = collector_script(run.timeline, None)
    done = subprocess.run(
        ["kubectl", "--kubeconfig", kubeconfig, "-n", "pathcreators-system", "exec", "-i",
         "deploy/pathcreators-api", "--", "python", "-"],
        input=script,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )  # fmt: skip
    line = next((x for x in done.stdout.splitlines() if x.startswith("PILOT-RESULTS ")), None)
    assert line, f"collectors failed in the pod: {done.stderr[-1500:]}"
    results: list[dict[str, Any]] = json.loads(line.removeprefix("PILOT-RESULTS "))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--mailpit", default="http://127.0.0.1:18025")
    parser.add_argument("--kubeconfig", default=os.environ.get("KUBECONFIG", ""))
    parser.add_argument("--out", default="../docs/pilot/results")
    parser.add_argument("--sessions-dir", default=str(REPO / ".run" / "pilot" / "staging-sessions"))
    args = parser.parse_args()
    run = Run(args)
    (run.work / "bin").mkdir(parents=True)
    assert CLAUDE is not None, "needs the Claude Code CLI"
    (run.work / "bin" / "claude").symlink_to(Path(CLAUDE).resolve())
    # A staging build: the staging address built in, as a release for that server would have
    # it (Creator asks before using any other server, and has no --yes for that: R-03).
    flag = f"-X github.com/estephanbe/pathcreators/cli/internal/config.DefaultServer={run.base}"
    subprocess.run(
        ["go", "build", "-ldflags", flag, "-o", str(run.creator), "."],
        cwd=REPO / "cli",
        check=True,
        timeout=600,
    )
    failed = None
    try:
        setup(run)
        register(run)
        approve_and_environment(run)
        wait_for_window(run)
        install_and_first_session(run)
        build_night(run)
        quota_drill(run)
        help_requests(run)
        not_here(run)
        close(run)
    except Exception as error:  # keep what was recorded, then report
        failed = f"{type(error).__name__}: {error}"[:500]
        sys.stderr.write(f"stopped: {failed}" + "\n")
    run.timeline.notes["claude_code_sessions"] = run.sessions
    run.timeline.notes["stopped"] = failed
    run.timeline.notes["domain"] = run.domain
    run.timeline.ended_at = utcnow().isoformat()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tl_path = run.work / f"{run.timeline.run_id}.timeline.json"
    run.timeline.save(tl_path)
    sys.stdout.write(f"timeline: {tl_path}" + "\n")
    if args.kubeconfig and run.timeline.event_id:
        raw = collect_in_pod(run, args.kubeconfig)
        fields = {f.name for f in dataclasses.fields(MetricResult)}
        results = [MetricResult(**{k: v for k, v in r.items() if k in fields}) for r in raw]
        write(out, run.timeline.run_id, results, run.timeline)
        for r in results:
            sys.stdout.write(f"{r.id:5} {r.verdict:8} {r.display}" + "\n")
    assert not any(k in tl_path.read_text() for k in ("sk-ant-", "pcb_")), "a secret shape"
    shutil.copy(tl_path, out / tl_path.name)
    return 1 if failed else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONHASHSEED", secrets.token_hex(2))
    sys.exit(main())
