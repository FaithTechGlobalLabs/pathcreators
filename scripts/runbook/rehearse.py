# ruff: noqa: S101, S603, S607 - a rehearsal driver: asserts stop a failed step; it runs uv
"""Drive the runbook rehearsal (E15.S1) against the stand-in stack from ``stack.sh up``.

Every step goes through PathCreators' public API, the same calls its web app and Creator make,
signed in as the person who would do it (the event manager, a team leader, a builder). Sign-in
codes are read from the stack's Mailpit. Run one phase at a time, from ``backend/``::

    uv run python ../scripts/runbook/rehearse.py <phase>

Phases follow the runbook, in this order: ``platform`` (admin: keys and upstreams), ``setup``,
``teams``, ``readiness``, ``environments`` (look), ``retry``, ``repos``, ``chase``,
``builders`` (needs AI access open), ``support``, ``outage``, ``recover``, ``close``,
``report`` and ``after`` (once the grace has passed). One-offs: ``rotate`` (new upstream keys
after a fakes restart), ``repoint`` (upstream addresses), ``flags`` and ``intake`` (re-run
those parts of ``teams``). ``show`` prints one API answer as the manager: ``show /api/...``.

Throwaway state (ids, session cookies, builder tokens) lives in ``.run/runbook/rehearsal.json``,
never in git. Prints what each step returned, for docs/runbook/rehearsal-2026-11-29.md.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parents[2]
STATE_FILE = REPO / ".run" / "runbook" / "rehearsal.json"
API = f"http://127.0.0.1:{os.environ.get('PC_API_PORT', '59664')}"
MAILPIT = f"http://127.0.0.1:{os.environ.get('PC_MAILPIT_UI_PORT', '59663')}"
GITHUB = f"http://127.0.0.1:{os.environ.get('PC_RUNBOOK_GITHUB_PORT', '59667')}"
GATEWAY = f"http://127.0.0.1:{os.environ.get('PC_RUNBOOK_GATEWAY_PORT', '59668')}"
UPSTREAMS = os.environ.get("PC_RUNBOOK_UPSTREAM_PORTS", "59669,59670").split(",")
CHAT = f"http://127.0.0.1:{os.environ.get('PC_RUNBOOK_CHAT_PORT', '59671')}"
DOMAIN = "rehearsal.example.org"

ADMIN = f"alex.admin@{DOMAIN}"
MANAGER = f"sam.manager@{DOMAIN}"
# team name -> people: (local part, display name, is_builder, GitHub username or None)
TEAMS: dict[str, list[tuple[str, str, bool, str | None]]] = {
    "Lamplight": [
        ("leah", "Leah Lamp", True, "leah-builds"),
        ("maya", "Maya Stone", True, "maya-builds"),
        ("noah", "Noah Field", False, None),
    ],
    "Harbor": [
        ("hana", "Hana Port", True, "hana-dev"),
        ("omar", "Omar Quay", True, "omar-pcdemo-x9"),
        ("pia", "Pia Dock", True, None),
    ],
    "Cedar": [
        ("ben", "Ben Bark", True, "ben-cedar"),
    ],
}


def out(title: str, value: Any = None) -> None:
    sys.stdout.write(f"\n## {title}\n")
    if value is not None:
        text = value if isinstance(value, str) else json.dumps(value, indent=1, default=str)
        sys.stdout.write(text[:4000] + "\n")
    sys.stdout.flush()


def load() -> dict[str, Any]:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"cookies": {}, "tokens": {}, "ids": {}}


def save(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1))
    STATE_FILE.chmod(0o600)


STATE = load()


def email(local: str) -> str:
    return f"{local}@{DOMAIN}"


class Person:
    """A browser session for one person: cookies plus the CSRF token the web app would send."""

    def __init__(self, address: str) -> None:
        self.email = address
        self.http = httpx.Client(base_url=API, timeout=30)
        for name, value in STATE["cookies"].get(address, {}).items():
            self.http.cookies.set(name, value)
        self.csrf = ""
        self._session()
        if not self.signed_in:
            self._sign_in()

    def _session(self) -> None:
        body = self.http.get("/api/auth/session").json()
        self.csrf = body.get("csrf_token", "")
        self.signed_in = bool(body.get("user"))
        self.user = body.get("user") or {}

    def _sign_in(self) -> None:
        since = time.time()
        r = self.req("POST", "/api/auth/sign-in", {"email": self.email})
        assert r.status_code == 202, r.text
        code = ""
        for _ in range(60):
            found = httpx.get(
                f"{MAILPIT}/api/v1/search", params={"query": f'to:"{self.email}"'}
            ).json()
            for m in found.get("messages", []):
                created = datetime.fromisoformat(m["Created"].replace("Z", "+00:00"))
                if "sign-in code" in m["Subject"] and created.timestamp() >= since - 2:
                    code = re.search(r"\b(\d{6})\b", m["Subject"]).group(1)  # type: ignore[union-attr]
                    break
            if code:
                break
            time.sleep(0.5)
        assert code, f"no sign-in code for {self.email}"
        r = self.req("POST", "/api/auth/sign-in/code", {"email": self.email, "code": code})
        assert r.status_code < 300, r.text
        self._session()
        STATE["cookies"][self.email] = dict(self.http.cookies.items())
        save(STATE)

    def req(self, method: str, path: str, body: Any = None) -> httpx.Response:
        headers = {"X-CSRF-Token": self.csrf} if method != "GET" else {}
        return self.http.request(method, path, json=body, headers=headers)

    def get(self, path: str) -> Any:
        r = self.req("GET", path)
        if r.status_code >= 400:
            return {"status": r.status_code, "body": r.json() if r.content else None}
        return r.json()

    def call(self, method: str, path: str, body: Any = None) -> Any:
        r = self.req(method, path, body)
        payload = r.json() if r.content else None
        return {"status": r.status_code, "body": payload}


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def ids() -> dict[str, Any]:
    return STATE["ids"]


def grant(address: str, role: str) -> None:
    import subprocess

    subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "python",
            "-m",
            "pathcreators.domain.users",
            "grant",
            "--email",
            address,
            "--role",
            role,
        ],
        check=True,
        cwd=REPO / "backend",
    )


# --- phases -----------------------------------------------------------------------------


def phase_platform() -> None:
    """Before any event (platform admin, go-live): AI upstreams exist and are healthy."""
    grant(ADMIN, "admin")
    grant(MANAGER, "event-manager")
    admin = Person(ADMIN)
    keys = REPO / ".run" / "runbook" / "upstream-keys"
    for name, port, tier in (("mock-primary", UPSTREAMS[0], 1), ("mock-fallback", UPSTREAMS[1], 2)):
        cred = admin.call(
            "POST",
            "/api/admin/credentials",
            {
                "name": f"{name}-key",
                "kind": "anthropic_api_key",
                "description": "rehearsal fake upstream key",
                "value": (keys / name).read_text(),
            },
        )
        out(f"Keys: add {name}-key", {"status": cred["status"]})
        up = admin.call(
            "POST",
            "/api/admin/routing/upstreams",
            {
                "name": name,
                "type": "anthropic_api",
                "base_url": f"http://127.0.0.1:{port}",
                "credential": f"{name}-key",
                "tier": tier,
                "enabled": True,
            },
        )
        out(f"Upstream pool: add {name} (tier {tier})", up)
    out("Upstream pool", admin.get("/api/admin/routing/upstreams"))


def phase_rotate() -> None:
    """Keys > Rotate: give each stored upstream key its current value (after a fakes restart)."""
    admin = Person(ADMIN)
    keys = REPO / ".run" / "runbook" / "upstream-keys"
    for cred in admin.get("/api/admin/credentials"):
        name = cred["name"].removesuffix("-key")
        if (keys / name).exists():
            r = admin.call(
                "POST",
                f"/api/admin/credentials/{cred['id']}/rotate",
                {"value": (keys / name).read_text()},
            )
            out(f"Keys: Rotate {cred['name']}", {"status": r["status"]})


def phase_repoint() -> None:
    """Upstream pool > Edit > Address: point both upstreams at UPSTREAMS (used once, when the
    rehearsal swapped in fixed fakes; see the rehearsal record)."""
    admin = Person(ADMIN)
    for name, port in (("mock-primary", UPSTREAMS[0]), ("mock-fallback", UPSTREAMS[1])):
        r = admin.call(
            "PATCH",
            f"/api/admin/routing/upstreams/{name}",
            {"base_url": f"http://127.0.0.1:{port}"},
        )
        out(f"Edit {name}: address port {port}", {"status": r["status"]})


def phase_setup() -> None:
    """Weeks before: create the event; the form tells you the lowest spend cap."""
    sam = Person(MANAGER)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    body = {
        "name": "Rehearsal build night",
        "timezone": "Europe/London",
        "starts_at": iso(now + timedelta(minutes=20)),
        "build_starts_at": iso(now + timedelta(minutes=30)),
        "ends_at": iso(now + timedelta(hours=4)),
        "window_opens_at": iso(now + timedelta(minutes=12)),
        "window_closes_at": iso(now + timedelta(hours=3)),
        "max_teams": 3,
        "max_team_size": 4,
        "default_quotas": {"ai_tokens": 2_000_000, "ai_requests": 2000, "design_requests": 200},
        "spend_cap_usd": 5,
        "auto_approve_teams": False,
    }
    first = sam.call("POST", "/api/events", body)
    out("Create an event with a $5 spend cap", first)
    if first["status"] == 422:
        hint = first["body"]["detail"]["fields"].get("spend_cap_usd", "")
        low = re.search(r"at least \$(\d+)", hint)
        body["spend_cap_usd"] = max(int(low.group(1)) if low else 50, 1) + 10
    created = sam.call("POST", "/api/events", body)
    out(f"Create the event with a ${body['spend_cap_usd']} cap", created)
    event = created["body"]
    ids()["event"] = event["id"]
    save(STATE)
    out("Event: capacity", event.get("capacity"))
    out("Event: spend", event.get("spend"))
    hook = sam.call("PUT", f"/api/alerts/events/{event['id']}/webhook", {"url": f"{CHAT}/hook"})
    out("Alerts: Save webhook", hook)
    out(
        "Alerts: Send a test message",
        sam.call("POST", f"/api/alerts/events/{event['id']}/webhook/test"),
    )
    out("chat receiver got", httpx.get(f"{CHAT}/_fake/posts").json())


def phase_teams() -> None:
    """Teams register, invite members, members accept and fill in their intake (partly)."""
    event = ids()["event"]
    for team_name, people in TEAMS.items():
        leader_local = people[0][0]
        leader = Person(email(leader_local))
        leader.call("PATCH", "/api/auth/me", {"display_name": people[0][1]})
        made = leader.call(
            "POST", "/api/teams", {"event_id": event, "name": team_name, "is_builder": people[0][2]}
        )
        out(
            f"{team_name}: leader registers",
            {"status": made["status"], "team": (made["body"] or {}).get("status")},
        )
        team = made["body"]["id"]
        ids()[team_name] = team
        save(STATE)
        for local, name, is_builder, _gh in people[1:]:
            inv = leader.call("POST", f"/api/teams/{team}/invites", {"email": email(local)})
            out(f"{team_name}: invite {local}", {"status": inv["status"]})
            token = invite_token(email(local))
            member = Person(email(local))
            member.call("PATCH", "/api/auth/me", {"display_name": name})
            acc = member.call("POST", "/api/teams/invites/accept", {"token": token})
            out(f"{team_name}: {local} accepts", {"status": acc["status"]})
            uid = member.user.get("id")
            r = leader.call("PATCH", f"/api/teams/{team}/members/{uid}", {"is_builder": is_builder})
            out(
                f"{team_name}: leader marks {local} {'a builder' if is_builder else 'on the web'}",
                {"status": r["status"]},
            )
        leader.call(
            "PUT",
            f"/api/intake/teams/{team}/project",
            {"summary": f"{team_name}: a small app that helps a local church team."},
        )
        for local, _name, is_builder, gh in people:
            if team_name == "Harbor" and local == "pia":
                continue  # Pia never finishes her intake: chased in `chase`
            fill_intake(team, email(local), gh, is_builder)


def invite_token(address: str) -> str:
    for _ in range(40):
        found = httpx.get(f"{MAILPIT}/api/v1/search", params={"query": f'to:"{address}"'}).json()
        for m in found.get("messages", []):
            if "sign-in" in m["Subject"]:
                continue
            body = httpx.get(f"{MAILPIT}/api/v1/message/{m['ID']}").json()["Text"]
            hit = re.search(r"[#?&]token=([A-Za-z0-9_\-\.]+)", body) or re.search(
                r"/join[^\s]*#([A-Za-z0-9_\-\.]+)", body
            )
            if hit:
                return hit.group(1)
        time.sleep(0.5)
    raise AssertionError(f"no invitation email for {address}")


# Omar's Chromebook and Noah's missing laptop give the console device flags to act on.
DEVICES = {"omar": "chromebook", "noah": "no-laptop"}


def phase_flags() -> None:
    """Members join as participants; the leader marks who builds (Your team > Builder)."""
    for team_name, people in TEAMS.items():
        leader = Person(email(people[0][0]))
        for local, _name, is_builder, _gh in people[1:]:
            uid = Person(email(local)).user.get("id")
            r = leader.call(
                "PATCH", f"/api/teams/{ids()[team_name]}/members/{uid}", {"is_builder": is_builder}
            )
            out(f"{team_name}: {local} builder={is_builder}", {"status": r["status"]})


def phase_intake() -> None:
    """Re-run the intake answers (everyone but Pia)."""
    for team_name, people in TEAMS.items():
        for local, _name, is_builder, gh in people:
            if team_name == "Harbor" and local == "pia":
                continue
            fill_intake(ids()[team_name], email(local), gh, is_builder)


def fill_intake(team: str, address: str, gh: str | None, is_builder: bool) -> None:
    p = Person(address)
    if gh:
        httpx.post(f"{GITHUB}/_fake/users", json={"login": gh})
    patch: dict[str, Any] = {
        "skill_level": "some_experience",
        "roles": ["front_end"],
        "device_os": DEVICES.get(address.split("@")[0], "macos-13-plus"),
        "needs": "",
    }
    if gh:
        patch["github_username"] = gh
    r = p.call("PATCH", f"/api/intake/teams/{team}/me", patch)
    body = r["body"] or {}
    out(
        f"intake {address}",
        {"status": r["status"], "github": body.get("github"), "status_word": body.get("status")},
    )


def phase_readiness() -> None:
    """T-7 / T-2: the console's two overview sections, then approve or reject teams."""
    sam = Person(MANAGER)
    event = ids()["event"]
    summary = sam.get(f"/api/intake-summary/events/{event}")
    out("Who is coming: totals", summary.get("totals"))
    out(
        "Who is coming: who needs a nudge",
        [{"team": t["team_name"], "flagged": t["flagged"]} for t in summary.get("teams", [])],
    )
    out("Who is coming: reminders", summary.get("reminders"))
    teams = sam.get(f"/api/teams/events/{event}")
    out(
        "Event page: Teams",
        [{"name": t["name"], "status": t["status"]} for t in teams["teams"]]
        if isinstance(teams, dict) and "teams" in teams
        else teams,
    )
    for name in ("Lamplight", "Harbor"):
        r = sam.call(
            "POST",
            f"/api/teams/{ids()[name]}/approve",
            {"reason": "Welcome! See your team page for next steps."},
        )
        out(f"Approve {name}", {"status": r["status"], "team": (r["body"] or {}).get("status")})
    r = sam.call(
        "POST",
        f"/api/teams/{ids()['Cedar']}/reject",
        {"reason": "A team needs at least two people. Invite a teammate and tell us."},
    )
    out("Reject Cedar", {"status": r["status"], "team": (r["body"] or {}).get("status")})
    overview(sam)


def overview(sam: Person) -> None:
    o = sam.get(f"/api/console-overview/events/{ids()['event']}")
    if "teams" not in o:
        out("Teams at a glance (error)", o)
        return
    out("Teams at a glance: counts", o["counts"])
    out(
        "Teams at a glance: rows",
        [
            {
                "team": t["team_name"],
                "stage": t["stage"],
                "attention": t["attention"],
                "usernames": t["usernames"],
                "invites": t["invites"],
                "onboarded": t["onboarding"],
                "ai": {
                    k: t["ai"].get(k) for k in ("status", "percent_used", "used_usd", "budget_usd")
                },
                "help": t["help"],
            }
            for t in o["teams"]
        ],
    )


def phase_environments() -> None:
    sam = Person(MANAGER)
    env = sam.get(f"/api/team-environments/events/{ids()['event']}")
    out(
        "Team environments",
        [
            {
                "team": e["team_name"],
                "state": e.get("state"),
                "label": e.get("state_label"),
                "parts": [(p["part"], p["state"], p.get("last_error")) for p in e.get("parts", [])],
            }
            for e in env.get("environments", [])
        ]
        if isinstance(env, dict) and "environments" in env
        else env,
    )


def phase_retry() -> None:
    """Team environments > Retry, for each team whose setup failed."""
    sam = Person(MANAGER)
    for name in ("Lamplight", "Harbor"):
        r = sam.call("POST", f"/api/team-environments/teams/{ids()[name]}/retry")
        out(f"Team environments: Retry {name}", {"status": r["status"]})


def phase_repos() -> None:
    """Leaders create their repositories; GitHub invitations go out."""
    for name, people in TEAMS.items():
        if name == "Cedar":
            continue
        leader = Person(email(people[0][0]))
        team = ids()[name]
        info = leader.get(f"/api/team-repository/teams/{team}")
        out(
            f"{name}: Repository section",
            {k: info.get(k) for k in ("stage", "suggested_name", "can_create")},
        )
        if info.get("stage") == "can_create":
            r = leader.call(
                "POST", f"/api/team-repository/teams/{team}", {"name": info.get("suggested_name")}
            )
            out(f"{name}: Create repository", {"status": r["status"]})


def accept_github(gh: str) -> list[int]:
    token = httpx.post(f"{GITHUB}/_fake/users", json={"login": gh}).json()["token"]
    auth = {"Authorization": f"token {token}"}
    pending = httpx.get(f"{GITHUB}/api/v3/user/repository_invitations", headers=auth).json()
    for inv in pending:
        httpx.patch(f"{GITHUB}/api/v3/user/repository_invitations/{inv['id']}", headers=auth)
    return [inv["id"] for inv in pending]


def phase_chase() -> None:
    """Invite chasing: most people accept; Omar doesn't, Pia has no username. The manager
    finds them on the console and chases (Resend invite, the intake reminder)."""
    for gh in ("leah-builds", "maya-builds", "hana-dev"):
        out(f"{gh} accepts the GitHub invitation", accept_github(gh))
    time.sleep(3)
    sam = Person(MANAGER)
    overview(sam)
    team = ids()["Harbor"]
    repo = sam.get(f"/api/team-repository/teams/{team}")
    out(
        "Harbor: Repository > Invitations (as the manager)",
        [
            {"who": m.get("display_name"), "status": m.get("status"), "user_id": m.get("user_id")}
            for m in repo.get("members", [])
        ],
    )
    import subprocess

    run = subprocess.run(
        ["uv", "run", "--frozen", "python", "-m", "pathcreators.jobs", "run", "intake.reminders"],
        cwd=REPO / "backend",
        capture_output=True,
        text=True,
        check=False,
    )
    out(
        "Send the intake reminder now (jobs run intake.reminders)",
        {"exit": run.returncode, "tail": run.stdout[-300:] + run.stderr[-300:]},
    )
    for who in ("pia", "omar"):
        mails = httpx.get(
            f"{MAILPIT}/api/v1/search", params={"query": f'to:"{email(who)}"'}
        ).json()["messages"]
        out(f"{who}'s inbox", [m["Subject"] for m in mails])
    omar = next((m for m in repo.get("members", []) if m.get("display_name") == "Omar Quay"), None)
    if omar:
        r = sam.call("POST", f"/api/team-repository/teams/{team}/members/{omar['user_id']}/resend")
        out("Resend invite to Omar (manager)", r)


def phase_builders() -> None:
    """Builders sign in with Creator (device flow) and use Claude through the gateway."""
    for name, people in TEAMS.items():
        if name == "Cedar":
            continue
        for local, _n, is_builder, _gh in people:
            if not is_builder or local in ("pia",):
                continue
            token = device_login(local, ids()[name])
            STATE["tokens"][local] = token
            save(STATE)
            ok = ask_claude(token)
            out(f"{local}: creator login + one prompt", ok)


def device_login(local: str, team: str) -> str:
    c = httpx.Client(base_url=API, timeout=30)
    code = c.post(
        "/api/creator/device/code",
        data={
            "client_id": "creator",
            "client_name": "Creator rehearsal",
            "device_name": f"{local}-laptop",
        },
    ).json()
    p = Person(email(local))
    p.call("POST", "/api/creator/device/lookup", {"user_code": code["user_code"]})
    r = p.call(
        "POST", "/api/creator/device/approve", {"user_code": code["user_code"], "team_id": team}
    )
    assert r["status"] < 300, r
    tok = c.post(
        "/api/creator/device/token",
        data={
            "device_code": code["device_code"],
            "client_id": "creator",
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
    ).json()
    assert "access_token" in tok, tok
    return str(tok["access_token"])


def ask_claude(token: str, text: str = "Say hello") -> dict[str, Any]:
    r = httpx.post(
        f"{GATEWAY}/v1/messages",
        timeout=30,
        headers={"x-api-key": token, "anthropic-version": "2023-06-01"},
        json={
            "model": "claude-sonnet-4-5",
            "max_tokens": 64,
            "messages": [{"role": "user", "content": text}],
        },
    )
    return {"status": r.status_code, "body": r.text[:300]}


def phase_support() -> None:
    """Support playbook: a builder asks for help; the manager handles it in the inbox."""
    team = ids()["Harbor"]
    hana = Person(email("hana"))
    if not hana.get(f"/api/help/teams/{team}/mine").get("requests"):
        r = hana.call(
            "POST",
            f"/api/help/teams/{team}",
            {"message": "Omar says he never got the GitHub invite."},
        )
        out("Hana presses Get help", r)
    sam = Person(MANAGER)
    inbox = sam.get(f"/api/help/events/{ids()['event']}")
    out("Help requests inbox", inbox)
    item = inbox["requests"][0]
    detail = sam.get(f"/api/help/requests/{item['id']}")
    out("Show the team context", detail)
    me = sam.user["id"]
    out(
        "Assign to me",
        sam.call("PATCH", f"/api/help/requests/{item['id']}", {"handled_by_user_id": me}),
    )
    out("Omar accepts after the resend", accept_github("omar-pcdemo-x9"))
    out(
        "Resolve with a note",
        sam.call(
            "PATCH",
            f"/api/help/requests/{item['id']}",
            {
                "status": "resolved",
                "note": "Omar is in now. Ask him to run creator setup to get the code.",
            },
        ),
    )
    out("Hana sees", hana.get(f"/api/help/teams/{team}/mine"))

    # A builder runs `creator doctor --send` (the golden request Creator sends, E11.S2).
    golden = json.loads(
        (REPO / "cli" / "cmd" / "testdata" / "help_request.golden.json").read_text()
    )
    r = httpx.post(
        f"{API}/api/help/creator",
        json=golden,
        headers={"Authorization": f"Bearer {STATE['tokens']['maya']}"},
    )
    out("Maya runs creator doctor --send", {"status": r.status_code})
    inbox = sam.get(f"/api/help/events/{ids()['event']}?status=open")
    newest = inbox["requests"][0]
    out(
        "Open requests",
        [
            {"team": i.get("team_name"), "source": i.get("source"), "doctor": i.get("doctor")}
            for i in inbox["requests"]
        ],
    )
    detail = sam.get(f"/api/help/requests/{newest['id']}")
    out("Show the team context and doctor report", detail)
    out(
        "Note for the member",
        sam.call(
            "PATCH",
            f"/api/help/requests/{newest['id']}",
            {
                "handled_by_user_id": me,
                "status": "in_progress",
                "note": "We're checking the AI gateway. Keep working; we'll tell you when "
                "it's back.",
            },
        ),
    )


def phase_outage() -> None:
    """Gateway / upstream outage: the primary fails; the fallback takes over; then both fail."""
    httpx.post(f"http://127.0.0.1:{UPSTREAMS[0]}/_fake/mode", json={"mode": "error500"})
    leah = STATE["tokens"]["leah"]
    results = [ask_claude(leah, f"prompt {i}")["status"] for i in range(6)]
    out("Primary failing: builder prompts", results)
    admin = Person(ADMIN)
    out(
        "Upstream pool (health)",
        [
            {
                "name": u["name"],
                "enabled": u["enabled"],
                "state": (u.get("health") or {}).get("state"),
                "last_error": (u.get("health") or {}).get("last_error"),
            }
            for u in admin.get("/api/admin/routing/upstreams")
        ],
    )
    httpx.post(f"http://127.0.0.1:{UPSTREAMS[1]}/_fake/mode", json={"mode": "error500"})
    results = [ask_claude(leah, f"prompt b{i}") for i in range(25)]
    out("Both failing: builder prompts", [r["status"] for r in results])
    out("Both failing: what the builder sees", results[-1])


def phase_recover() -> None:
    for port in UPSTREAMS:
        httpx.post(f"http://127.0.0.1:{port}/_fake/mode", json={"mode": "ok"})
    sam = Person(MANAGER)
    out("Alerts panel", sam.get(f"/api/alerts/events/{ids()['event']}"))
    out("chat receiver got", httpx.get(f"{CHAT}/_fake/posts").json())
    leah = STATE["tokens"]["leah"]
    for _ in range(30):  # the breaker lets one probe through per cooldown
        answer = ask_claude(leah, "are we back?")
        if answer["status"] == 200:
            break
        time.sleep(5)
    out("After recovery: a prompt", answer)
    event = sam.get(f"/api/events/{ids()['event']}")
    later = datetime.fromisoformat(event["window_closes_at"]) + timedelta(minutes=30)
    r = sam.call(
        "POST",
        f"/api/events/{ids()['event']}/window/extend",
        {"closes_at": iso(later), "reason": "AI was down for about 10 minutes"},
    )
    out(
        "Keep AI access open longer (+30 min for the outage)",
        {"status": r["status"], "closes": (r["body"] or {}).get("window_closes_at")},
    )


def phase_close() -> None:
    """Close-out: close AI access now; after the grace the close policy runs."""
    sam = Person(MANAGER)
    r = sam.call(
        "POST",
        f"/api/events/{ids()['event']}/window/close",
        {"reason": "Rehearsal: close-out drill"},
    )
    out("Close AI access now", {"status": r["status"], "event": (r["body"] or {}).get("status")})
    out("A builder prompt after the close", ask_claude(STATE["tokens"]["leah"], "one more"))


def phase_report() -> None:
    sam = Person(MANAGER)
    event = ids()["event"]
    out("Close report", sam.get(f"/api/team-close/events/{event}/report"))
    leah = Person(email("leah"))
    out(
        "Lamplight: Hosting and after the event",
        leah.get(f"/api/team-close/teams/{ids()['Lamplight']}"),
    )


def phase_after() -> None:
    """After the close: leaders ask to move repos, the manager cancels one, a member downloads
    the database copy, and the manager exports the close report."""
    sam = Person(MANAGER)
    event = ids()["event"]
    for name, leader in (("Lamplight", "leah"), ("Harbor", "hana")):
        p = Person(email(leader))
        r = p.call("POST", f"/api/team-close/teams/{ids()[name]}/transfer")
        out(f"{name}: leader presses Move it to my GitHub account", r)
    r = sam.call("POST", f"/api/team-close/teams/{ids()['Harbor']}/transfer/cancel")
    out("Close report: Cancel the move (Harbor)", {"status": r["status"]})
    maya = Person(email("maya"))
    link = maya.call("POST", f"/api/team-close/teams/{ids()['Lamplight']}/database-download")
    out(
        "Maya presses Download the database",
        {"status": link["status"], "keys": sorted((link["body"] or {}).keys())},
    )
    url = (link["body"] or {}).get("url") or (link["body"] or {}).get("download_url")
    if url:
        got = maya.http.get(url if url.startswith("/") else url.replace(API, ""))
        out(
            "Download",
            {
                "status": got.status_code,
                "bytes": len(got.content),
                "type": got.headers.get("content-type"),
            },
        )
        again = maya.http.get(url if url.startswith("/") else url.replace(API, ""))
        out("Same link a second time", {"status": again.status_code})
    csv = sam.req("GET", f"/api/team-close/events/{event}/report.csv")
    out("Export as CSV", csv.text[:800])


def phase_show(path: str) -> None:
    out(path, Person(MANAGER).get(path))


PHASES = {name[6:]: fn for name, fn in globals().items() if name.startswith("phase_")}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in PHASES:
        sys.exit(f"usage: rehearse.py {'|'.join(PHASES)}")
    PHASES[sys.argv[1]](*sys.argv[2:])
