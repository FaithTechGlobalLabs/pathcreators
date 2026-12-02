# ruff: noqa: S101, S603, S607 - a smoke driver: asserts stop a failed step; it runs kubectl
"""Smoke-test the DigitalOcean staging pilot end to end.

See docs/engineering/staging-on-digitalocean.md.

Through the public HTTPS endpoint, as the web app and Creator would:

1. ``health``    TLS verifies, ``/api/health`` is healthy with the database connected, and
                 ``/`` serves the web app.
2. ``signin``    a magic-link sign-in; the link is read from the in-cluster Mailpit
                 (port-forwarded).
3. ``upstream``  the admin stores the mock upstream's key and registers it (Keys, Upstream pool).
4. ``team``      a manager creates an event, a team registers, gets approved, and its environment
                 is built by the orchestrator (namespace, database, deploy identity).
5. ``gateway``   a builder signs in with the device flow and Claude Code's request goes through
                 ``https://gateway.<domain>`` to the mock upstream.
6. ``isolation`` from a pod in a team namespace, the platform Postgres and the cache are
                 unreachable and the teams Postgres is reachable (the DB firewalls trust the
                 whole cluster, so the team egress NetworkPolicy is the boundary).
7. ``drift``     every public address of the platform Postgres and the cache is on the team
                 egress deny list the worker runs with (the list is a DNS snapshot).
8. ``webapp``    a minimal web server behind the team's ``web`` Service answers at
                 ``https://<team>.<event>.apps.<zone>`` with a verified certificate.
9. ``cleanup``   the throwaway event stops using AI (AI access closed now) and, if it hasn't
                 started yet, its team is withdrawn. The app can't delete or end an event early,
                 so the event is made as short as the rules allow (``team``): it ends about an
                 hour after the run and then leaves the organisers' home page.

The smoke accounts get plain names (``Smoke Organiser``…) through the profile API whenever they
sign in, so an account with a wrong name is put right by the next run.

Terraform outputs (``drift``, ``isolation``) are read from the live state without running
Terraform (``scripts/tf_outputs.py``): set ``PC_TFSTATE_DIR`` as in the runbook.

Run from ``backend/`` (httpx), with KUBECONFIG pointing at the staging cluster and Mailpit
forwarded (``kubectl -n pathcreators-system port-forward svc/pathcreators-mailpit 18025:8025``)::

    uv run python ../scripts/staging_do_smoke.py --domain staging.pathcreators.estephanbe.com all

Secrets are never printed: the mock key is read from a file, session cookies stay in memory.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tf_outputs

ORG = "smoke.pc-staging.example.org"
ADMIN = f"admin@{ORG}"
MANAGER = f"manager@{ORG}"
LEADER = f"leader@{ORG}"
MEMBER = f"member@{ORG}"
NAMES = {
    ADMIN: "Smoke Admin",
    MANAGER: "Smoke Organiser",
    LEADER: "Smoke Leader",
    MEMBER: "Smoke Member",
}
RESULTS: list[tuple[str, bool, str]] = []


def record(step: str, ok: bool, detail: str) -> None:
    RESULTS.append((step, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {step}: {detail}", flush=True)


class Ctx:
    def __init__(self, args: argparse.Namespace) -> None:
        self.base = f"https://{args.domain}"
        self.gateway = f"https://gateway.{args.domain}"
        self.mailpit = args.mailpit.rstrip("/")
        self.verify: Any = args.cacert or True
        self.mock_key_file = Path(args.mock_key_file)
        self.mock_url = args.mock_url
        self.people: dict[str, Person] = {}
        self.ids: dict[str, str] = {}

    def person(self, address: str) -> Person:
        if address not in self.people:
            self.people[address] = Person(self, address)
        return self.people[address]


class Person:
    """One browser session: cookies plus the CSRF token the web app sends."""

    def __init__(self, ctx: Ctx, address: str) -> None:
        self.ctx = ctx
        self.email = address
        self.http = httpx.Client(base_url=ctx.base, timeout=30, verify=ctx.verify)
        self.csrf = ""
        self.user: dict[str, Any] = {}
        self.session()
        if not self.user:
            self.sign_in_by_link()
        self.ensure_name()

    def ensure_name(self) -> None:
        """Give a smoke account its plain name (the app's own profile API)."""
        name = NAMES.get(self.email)
        if not name or self.user.get("display_name") == name:
            return
        status, body = self.call("PATCH", "/api/auth/me", {"display_name": name})
        assert status < 300, f"name for {self.email}: {status} {str(body)[:200]}"
        self.user = body if isinstance(body, dict) else self.user

    def session(self) -> None:
        body = self.http.get("/api/auth/session").json()
        self.csrf = body.get("csrf_token", "")
        self.user = body.get("user") or {}

    def req(self, method: str, path: str, body: Any = None, **kw: Any) -> httpx.Response:
        headers = {"X-CSRF-Token": self.csrf} if method != "GET" else {}
        return self.http.request(method, path, json=body, headers=headers, **kw)

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        r = self.req(method, path, body)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, r.text[:300]

    def sign_in_by_link(self) -> None:
        since = time.time()
        r = self.req("POST", "/api/auth/sign-in", {"email": self.email})
        assert r.status_code == 202, f"sign-in start: {r.status_code} {r.text[:200]}"
        token = mail_token(self.ctx, self.email, since, r"/sign-in/link#token=([A-Za-z0-9_\-\.]+)")
        preview = self.req("POST", "/api/auth/sign-in/link/preview", {"token": token})
        assert preview.status_code < 300, f"link preview: {preview.status_code}"
        done = self.req("POST", "/api/auth/sign-in/link", {"token": token})
        assert done.status_code < 300, f"link sign-in: {done.status_code} {done.text[:200]}"
        self.session()
        assert self.user, "no user after the link sign-in"


def mail_token(ctx: Ctx, address: str, since: float, pattern: str) -> str:
    for _ in range(90):
        found = httpx.get(
            f"{ctx.mailpit}/api/v1/search", params={"query": f'to:"{address}"'}, timeout=10
        ).json()
        for m in found.get("messages", []):
            created = datetime.fromisoformat(m["Created"].replace("Z", "+00:00")).timestamp()
            if created < since - 5:
                continue
            text = httpx.get(f"{ctx.mailpit}/api/v1/message/{m['ID']}", timeout=10).json()["Text"]
            hit = re.search(pattern, text)
            if hit:
                return hit.group(1)
        time.sleep(1)
    raise AssertionError(f"no matching email for {address} in Mailpit")


def kubectl_api(*args: str) -> str:
    run = subprocess.run(
        ["kubectl", "-n", "pathcreators-system", "exec", "deploy/pathcreators-api", "--", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert run.returncode == 0, f"{args[:4]}: {run.stderr[-300:]}"
    return run.stdout


def grant(address: str, role: str) -> None:
    kubectl_api(
        "python", "-m", "pathcreators.domain.users", "grant", "--email", address, "--role", role
    )


# --- steps ---------------------------------------------------------------------------------


def step_health(ctx: Ctx) -> None:
    r = httpx.get(f"{ctx.base}/api/health", verify=ctx.verify, timeout=30)
    body = r.json()
    ok = r.status_code == 200 and body.get("status") == "healthy"
    db = (body.get("database") or {}).get("status")
    record(
        "HTTPS + API health",
        ok and db == "connected",
        f"{r.status_code} status={body.get('status')} database={db}",
    )
    web = httpx.get(f"{ctx.base}/", verify=ctx.verify, timeout=30)
    record(
        "Web app on /", web.status_code == 200 and "<html" in web.text.lower(), f"{web.status_code}"
    )
    gw = httpx.post(f"{ctx.gateway}/v1/messages", json={}, verify=ctx.verify, timeout=30)
    record(
        "AI gateway host over TLS",
        gw.status_code in (401, 403),
        f"{gw.status_code} without a token",
    )


def step_signin(ctx: Ctx) -> None:
    grant(ADMIN, "admin")
    grant(MANAGER, "event-manager")
    admin = ctx.person(ADMIN)
    record(
        "Magic-link sign-in (Mailpit)",
        bool(admin.user),
        f"signed in, roles={admin.user.get('roles')}",
    )


def step_upstream(ctx: Ctx) -> None:
    admin = ctx.person(ADMIN)
    status, existing = admin.call("GET", "/api/admin/routing/upstreams")
    if status == 200 and any(u.get("name") == "pc-staging-mock" for u in existing):
        record("Mock upstream registered", True, "already present")
        return
    status, _ = admin.call(
        "POST",
        "/api/admin/credentials",
        {
            "name": "pc-staging-mock-key",
            "kind": "anthropic_api_key",
            "description": "staging pilot: in-cluster mock Anthropic upstream",
            "value": ctx.mock_key_file.read_text().strip(),
        },
    )
    record("Keys: store the mock key", status < 300 or status == 409, f"{status}")
    status, up = admin.call(
        "POST",
        "/api/admin/routing/upstreams",
        {
            "name": "pc-staging-mock",
            "type": "anthropic_api",
            "base_url": ctx.mock_url,
            "credential": "pc-staging-mock-key",
            "tier": 1,
            "enabled": True,
        },
    )
    record("Upstream pool: add pc-staging-mock", status < 300, f"{status} {json.dumps(up)[:160]}")


def smoke_event(now: datetime) -> dict[str, Any]:
    """The throwaway event: AI access opens in 2 minutes, for the shortest time the app allows
    (1 hour), and the event ends as AI access closes. Ended events leave the home page, and the
    app has no way to end or delete an event early (``cleanup``)."""
    now = now.replace(second=0, microsecond=0)
    opens = now + timedelta(minutes=2)
    closes = opens + timedelta(hours=1, minutes=5)
    return {
        "name": f"Staging smoke {now:%Y%m%d-%H%M}",
        "timezone": "UTC",
        "starts_at": (now + timedelta(minutes=3)).isoformat(),
        "build_starts_at": (now + timedelta(minutes=4)).isoformat(),
        "ends_at": closes.isoformat(),
        "window_opens_at": opens.isoformat(),
        "window_closes_at": closes.isoformat(),
        "max_teams": 3,
        "max_team_size": 4,
        "default_quotas": {"ai_tokens": 200_000, "ai_requests": 200, "design_requests": 20},
        "spend_cap_usd": 50,
        "auto_approve_teams": False,
    }


def step_team(ctx: Ctx) -> None:
    manager = ctx.person(MANAGER)
    body = smoke_event(datetime.now(UTC))
    status, event = manager.call("POST", "/api/events", body)
    if status == 422:
        hint = json.dumps(event)
        low = re.search(r"at least \$(\d+)", hint)
        body["spend_cap_usd"] = (int(low.group(1)) if low else 100) + 10
        status, event = manager.call("POST", "/api/events", body)
    record("Event created", status < 300, f"{status} spend_cap={body['spend_cap_usd']}")
    assert status < 300, event
    ctx.ids["event"] = event["id"]

    leader = ctx.person(LEADER)
    status, team = leader.call(
        "POST", "/api/teams", {"event_id": event["id"], "name": "Smoke Team", "is_builder": True}
    )
    record("Team registered", status < 300, f"{status}")
    assert status < 300, team
    ctx.ids["team"] = team["id"]
    since = time.time()
    status, _ = leader.call("POST", f"/api/teams/{team['id']}/invites", {"email": MEMBER})
    token = mail_token(ctx, MEMBER, since, r"[#?&]token=([A-Za-z0-9_\-\.]+)")
    member = ctx.person(MEMBER)
    status, _ = member.call("POST", "/api/teams/invites/accept", {"token": token})
    record("Member invited and joined", status < 300, f"{status}")
    leader.call(
        "PUT", f"/api/intake/teams/{team['id']}/project", {"summary": "Smoke test: a small app."}
    )
    for p in (leader, member):
        p.call(
            "PATCH",
            f"/api/intake/teams/{team['id']}/me",
            {
                "skill_level": "some_experience",
                "roles": ["front_end"],
                "device_os": "macos-13-plus",
                "needs": "",
            },
        )
    status, approved = manager.call(
        "POST", f"/api/teams/{team['id']}/approve", {"reason": "Welcome (staging smoke test)."}
    )
    record("Team approved", status < 300, f"{status} team={(approved or {}).get('status')}")

    last: Any = None
    for _ in range(60):
        status, env = manager.call("GET", f"/api/team-environments/events/{event['id']}")
        envs = env.get("environments", []) if isinstance(env, dict) else []
        last = [
            (e.get("state"), [(p["part"], p["state"]) for p in e.get("parts", [])]) for e in envs
        ]
        if envs and all(
            e.get("state") in ("ready", "awaiting_repo", "failed", "error") for e in envs
        ):
            break
        time.sleep(10)
    # Without GitHub (G-8) a built environment waits for its repository: awaiting_repo.
    ready = bool(last) and all(
        s in ("ready", "awaiting_repo") and all(ps == "succeeded" for _, ps in parts)
        for s, parts in last
    )
    record("Team environment built (orchestrator)", ready, json.dumps(last)[:400])


def step_gateway(ctx: Ctx) -> None:
    leader = ctx.person(LEADER)
    c = httpx.Client(base_url=ctx.base, timeout=30, verify=ctx.verify)
    code = c.post(
        "/api/creator/device/code",
        data={
            "client_id": "creator",
            "client_name": "staging smoke",
            "device_name": "smoke-laptop",
        },
    ).json()
    leader.call("POST", "/api/creator/device/lookup", {"user_code": code["user_code"]})
    status, _ = leader.call(
        "POST",
        "/api/creator/device/approve",
        {"user_code": code["user_code"], "team_id": ctx.ids["team"]},
    )
    record("Creator device sign-in approved", status < 300, f"{status}")
    tok = c.post(
        "/api/creator/device/token",
        data={
            "device_code": code["device_code"],
            "client_id": "creator",
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
    ).json()
    assert "access_token" in tok, {k: v for k, v in tok.items() if k != "access_token"}
    # The event's build window opens a few minutes after it is created (step_team): AI access
    # is refused until then, so wait for it.
    for _ in range(40):
        r = httpx.post(
            f"{ctx.gateway}/v1/messages",
            timeout=60,
            verify=ctx.verify,
            headers={"x-api-key": tok["access_token"], "anthropic-version": "2023-06-01"},
            json={
                "model": "claude-sonnet-4-5",
                "max_tokens": 64,
                "messages": [{"role": "user", "content": "Say hello"}],
            },
        )
        if not (r.status_code == 429 and "has not opened" in r.text):
            break
        time.sleep(15)
    body = r.text[:200].replace("\n", " ")
    record(
        "Claude request through the gateway to the mock",
        r.status_code == 200 and "content" in r.text,
        f"{r.status_code} {body}",
    )


REPO = Path(__file__).resolve().parents[1]
INFRA = REPO / "infra" / "terraform" / "envs" / "staging" / "10-infra"
PROBE_IMAGE = "busybox:1.37"


def db_targets() -> dict[str, str]:
    """host:port of the platform Postgres, the cache and the teams Postgres (Terraform outputs,
    read from the state without running Terraform; only the hosts and ports are read, never
    printed with a credential)."""

    def out(name: str) -> dict[str, Any]:
        return dict(tf_outputs.output(INFRA, name))

    platform, cache, teams = out("platform_db"), out("cache"), out("teams_db")
    return {
        "platform-db": f"{platform['private_host']}:{platform['port']}",
        "platform-db-public": f"{platform['host']}:{platform['port']}",
        "cache": f"{cache['private_host']}:{cache['port']}",
        "cache-public": f"{cache['host']}:{cache['port']}",
        "teams-db": f"{teams['private_host']}:{teams['port']}",
    }


def step_drift(ctx: Ctx) -> None:
    """Every IPv4 address the platform Postgres and the cache publish now is on the team egress
    deny list the worker actually runs with (PATHCREATORS_TEAM_NAMESPACE_INTERNET_EXCEPT). The
    list is a DNS snapshot (scripts/staging-do-values.sh), so a changed address fails here, as
    it does in the pc-staging-db-ip-drift CronJob."""
    targets = db_targets()
    hosts = [targets[k].rsplit(":", 1)[0] for k in ("platform-db-public", "cache-public")]
    found = {
        f"{info[4][0]}/32"
        for host in hosts
        for info in socket.getaddrinfo(host, None, socket.AF_INET)
    }
    run = subprocess.run(
        [
            "kubectl",
            "-n",
            "pathcreators-system",
            "get",
            "deploy",
            "pathcreators-worker",
            "-o",
            "json",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    env = {
        e["name"]: e.get("value", "")
        for c in json.loads(run.stdout)["spec"]["template"]["spec"]["containers"]
        for e in c.get("env", [])
    }
    denied = set(json.loads(env.get("PATHCREATORS_TEAM_NAMESPACE_INTERNET_EXCEPT", "[]")))
    missing = sorted(found - denied)
    record(
        "Public DB addresses are all on the deployed team egress deny list",
        bool(found) and not missing,
        f"{len(found)} address(es), not denied: {len(missing)}",
    )


def team_namespace(ctx: Ctx) -> str:
    run = subprocess.run(
        ["kubectl", "get", "ns", "-l", "pathcreators.io/kind=team", "-o", "name"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    names = [n.split("/", 1)[1] for n in run.stdout.split()]
    team = ctx.ids.get("team", "").replace("-", "")
    mine = [n for n in names if team and n.endswith(team)]
    assert mine or names, "no team namespace on the cluster (run the team step first)"
    return (mine or names)[0]


def step_isolation(ctx: Ctx) -> None:
    """From a pod in a team namespace (on the teams pool, under the team's own egress
    NetworkPolicy): the platform Postgres and the cache must be unreachable at both their
    private and their public host:port, and the teams Postgres (where the team's own
    database lives) reachable at its private host."""
    targets = db_targets()
    ns = team_namespace(ctx)
    script = "; ".join(
        f"if nc -z -w 5 {hp.split(':')[0]} {hp.split(':')[1]}; then echo {name}=open; "
        f"else echo {name}=closed; fi"
        for name, hp in targets.items()
    )
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"generateName": "pc-isolation-probe-", "namespace": ns},
        "spec": {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "nodeSelector": {"pathcreators.io/pool": "teams"},
            "tolerations": [
                {
                    "key": "pathcreators.io/pool",
                    "operator": "Equal",
                    "value": "teams",
                    "effect": "NoSchedule",
                }
            ],
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 65534,
                "runAsGroup": 65534,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": "probe",
                    "image": PROBE_IMAGE,
                    "command": ["sh", "-c", script],
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"cpu": "100m", "memory": "32Mi"},
                    },
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "readOnlyRootFilesystem": True,
                        "capabilities": {"drop": ["ALL"]},
                    },
                }
            ],
        },
    }
    made = subprocess.run(
        ["kubectl", "create", "-o", "name", "-f", "-"],
        input=json.dumps(pod),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert made.returncode == 0, made.stderr[-300:]
    name = made.stdout.strip().split("/", 1)[1]
    try:
        for _ in range(60):
            phase = subprocess.run(
                ["kubectl", "-n", ns, "get", "pod", name, "-o", "jsonpath={.status.phase}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            ).stdout
            if phase in ("Succeeded", "Failed"):
                break
            time.sleep(3)
        logs = subprocess.run(
            ["kubectl", "-n", ns, "logs", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        ).stdout
    finally:
        subprocess.run(
            ["kubectl", "-n", ns, "delete", "pod", name, "--wait=false"],
            capture_output=True,
            check=False,
            timeout=30,
        )
    seen = dict(line.split("=", 1) for line in logs.split() if "=" in line)
    for target, what in (
        ("platform-db", "the platform Postgres (private host)"),
        ("platform-db-public", "the platform Postgres (public host)"),
        ("cache", "the cache (private host)"),
        ("cache-public", "the cache (public host)"),
    ):
        record(
            f"Team pod cannot reach {what}",
            seen.get(target) == "closed",
            f"{ns}: {target}={seen.get(target)}",
        )
    record(
        "Team pod reaches the teams Postgres (its own database)",
        seen.get("teams-db") == "open",
        f"teams-db={seen.get('teams-db')}",
    )


WEB_IMAGE = "nginxinc/nginx-unprivileged:1.27-alpine"


def kube(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["kubectl", *args], input=stdin, capture_output=True, text=True, check=False, timeout=120
    )


def step_webapp(ctx: Ctx) -> None:
    """The team's web address serves over HTTPS with a publicly trusted certificate: a minimal
    web server behind the team's Service ``web:80`` (what a team deploy would create, within the
    team policies), fetched at ``https://<team>.<event>.apps.<zone>`` from outside."""
    ns = team_namespace(ctx)
    host = kube("-n", ns, "get", "httproute", "web", "-o", "jsonpath={.spec.hostnames[0]}").stdout
    assert host, f"no route in {ns} (the web_address part didn't finish)"
    labels = {"app.kubernetes.io/name": "web"}
    pod_spec = {
        "automountServiceAccountToken": False,
        "nodeSelector": {"pathcreators.io/pool": "teams"},
        "tolerations": [
            {"key": "pathcreators.io/pool", "operator": "Equal", "value": "teams"},
        ],
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 101,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": [
            {
                "name": "web",
                "image": WEB_IMAGE,
                "ports": [{"containerPort": 8080}],
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "capabilities": {"drop": ["ALL"]},
                },
            }
        ],
    }
    objects = [
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": "web", "namespace": ns, "labels": labels},
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": labels},
                "template": {"metadata": {"labels": labels}, "spec": pod_spec},
            },
        },
        {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {"name": "web", "namespace": ns, "labels": labels},
            "spec": {"selector": labels, "ports": [{"port": 80, "targetPort": 8080}]},
        },
    ]
    made = kube(
        "apply", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": objects})
    )
    assert made.returncode == 0, made.stderr[-300:]
    rolled = kube("-n", ns, "rollout", "status", "deploy/web", "--timeout=180s")
    assert rolled.returncode == 0, rolled.stderr[-300:]
    last = ""
    for _ in range(30):
        try:
            r = httpx.get(f"https://{host}/", verify=ctx.verify, timeout=15)
            last = f"{r.status_code}"
            if r.status_code == 200 and "nginx" in r.text.lower():
                break
        except httpx.HTTPError as error:
            last = f"{type(error).__name__}: {str(error)[:150]}"
        time.sleep(10)
    record(
        "Team web address over HTTPS (public certificate)",
        last == "200",
        f"https://{host}/ -> {last}",
    )


def step_cleanup(ctx: Ctx) -> None:
    """Leave nothing running: close the throwaway event's AI access now and, before the event
    starts, withdraw its team (the app refuses a withdrawal once the event has started). The
    event ends by itself shortly after (``smoke_event``); the app can't delete events."""
    event_id, team_id = ctx.ids.get("event"), ctx.ids.get("team")
    if not event_id:
        record("Cleanup", True, "no smoke event in this run (run it with `team`)")
        return
    manager = ctx.person(MANAGER)
    status, body = manager.call(
        "POST", f"/api/events/{event_id}/window/close", {"reason": "Staging smoke test finished."}
    )
    detail = body.get("detail") if isinstance(body, dict) else None
    code = detail.get("code") if isinstance(detail, dict) else None
    closed = status < 300 or code in ("window_already_closed", "window_not_open")
    record("Cleanup: AI access closed", closed, f"{status} {code or ''}".strip())
    status, event = manager.call("GET", f"/api/events/{event_id}")
    starts = event.get("starts_at") if isinstance(event, dict) else None
    ends = event.get("ends_at") if isinstance(event, dict) else None
    started = bool(starts) and datetime.fromisoformat(str(starts)) <= datetime.now(UTC)
    if team_id and not started:
        status, _ = ctx.person(LEADER).call("POST", f"/api/teams/{team_id}/withdraw")
        record("Cleanup: team withdrawn", status < 300, f"{status}")
    elif team_id:
        record("Cleanup: team left as is", True, f"the event has started; it ends at {ends}")


STEPS = {
    "health": step_health,
    "signin": step_signin,
    "upstream": step_upstream,
    "team": step_team,
    "gateway": step_gateway,
    "drift": step_drift,
    "isolation": step_isolation,
    "webapp": step_webapp,
    "cleanup": step_cleanup,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--cacert", default=None)
    parser.add_argument("--mailpit", default="http://127.0.0.1:18025")
    parser.add_argument(
        "--mock-key-file",
        default=str(Path(__file__).resolve().parents[1] / ".secrets/staging-do/mock/api_key"),
    )
    parser.add_argument("--mock-url", default="https://pc-staging-mock.pc-staging-mock.svc:8443")
    parser.add_argument("steps", nargs="+", choices=[*STEPS, "all"])
    args = parser.parse_args()
    ctx = Ctx(args)
    for name in list(STEPS) if "all" in args.steps else args.steps:
        try:
            STEPS[name](ctx)
        except Exception as error:  # report and go on to the next step
            record(name, False, f"{type(error).__name__}: {str(error)[:300]}")
    print("\nSUMMARY")
    for step, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {step}: {detail}")
    return 0 if all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
