"""The story demo, automated (E07.S4: GIT-07, GIT-08, HOST-02).

A team's repository is the starter template. The orchestrator gives the team its web address
(``web_address`` part: the event's wildcard certificate and listener on the shared Gateway,
the team's HTTPRoute). The template's own ``.github/workflows/deploy.yml`` then runs on this
machine, step by step, as GitHub would run it (``tests/fakes/actions``), with nothing but the
namespace's deploy kubeconfig: it reports the start, scans for secrets, builds, pushes to the
local registry, deploys by digest, and reports the end with a GitHub-style OIDC token.

1. First push: the template's page goes live at ``https://lumen.pc-e07s4.apps.<zone>`` through
   the shared Gateway, with a certificate from the local CA.
2. **Demo:** change the homepage, push: the team page goes Deploying → Live with the new
   commit, and curl over HTTPS shows the change.
3. A push that commits a token: the secret scan stops it before the build, the team page shows
   the failure, and the previous version stays live.
"""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
import socket
import ssl
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
import uvicorn

from pathcreators.deployments.oidc import set_verifier
from pathcreators.deployments.routes import render_event_listener
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.domain.events.models import Event
from pathcreators.integrations.kubernetes.team_namespace import deploy_kubeconfig
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileContext, ReconcileError
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.web_address import WebAddressReconciler
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.orchestrator.state.names import team_names
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import TeamRepository
from tests.db._auth_support import AuthHarness
from tests.db.deploy.conftest import (
    CLUSTER,
    GATEWAY_NS,
    HTTPS_PORT,
    IMAGE_PATH,
    PREFIX,
    REGISTRY_PORT,
    SYSTEM_NS,
    Cluster,
    kubectl,
)
from tests.db.test_teams_api import People, _db, auth, make_event, people, register, send
from tests.fakes.actions import FakeActionsOidc, RunClaims, WorkflowRun, run_workflow
from tests.ports import bound_socket

__all__ = ["auth", "people"]

TEMPLATE = Path(__file__).resolve().parents[4] / "templates" / "team-repo"
ORG = "pc-e07s4-org"
EVENT_NAME = "pc-e07s4"
LEADER = "lena.leader@example.org"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=Lena", "-c", "user.email=lena@example.org", *args],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


async def fetch_https(host: str, ca_file: Path, *, expect: str, within: float = 90) -> str:
    """GET https://host:<gateway port>/ with only the local CA trusted, until ``expect`` shows
    (Envoy picks up a new route or certificate within seconds)."""
    context = ssl.create_default_context(cafile=str(ca_file))
    url = f"https://{host}:{HTTPS_PORT}/"
    deadline = asyncio.get_running_loop().time() + within
    last = ""
    async with httpx.AsyncClient(verify=context, timeout=10) as client:
        while True:
            try:
                response = await client.get(url)
                last = f"{response.status_code} {response.text[:200]}"
                if response.status_code == 200 and expect in response.text:
                    return response.text
            except httpx.HTTPError as exc:
                last = repr(exc)
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError(f"{url} never served {expect!r}; last: {last}")
            await asyncio.sleep(2)


def peer_certificate(host: str, ca_file: Path) -> dict[str, Any]:
    context = ssl.create_default_context(cafile=str(ca_file))
    with (
        socket.create_connection(("127.0.0.1", HTTPS_PORT), timeout=10) as raw,
        context.wrap_socket(raw, server_hostname=host) as tls,
    ):
        cert: dict[str, Any] = tls.getpeercert()  # type: ignore[assignment]
        return cert


def as_orchestrator(cluster: Cluster, *args: str, stdin: str | None = None) -> tuple[int, str]:
    """kubectl as the orchestrator's ServiceAccount, server-side dry run: admission decides,
    nothing is stored even if it wrongly allowed it."""
    done = kubectl(
        *args,
        "--dry-run=server",
        stdin=stdin,
        check=False,
        kubeconfig=str(cluster.orchestrator_kubeconfig),
    )
    return done.returncode, done.stdout + done.stderr


async def admission_refuses_what_isnt_a_per_event_listener(
    cluster: Cluster, event_id: uuid.UUID, event_slug: str
) -> None:
    """The orchestrator's rights next to the Gateway are only per-event listeners (E07.S4)."""
    ns = cluster.namespace_settings
    zone = cluster.apps_domain.removeprefix("apps.")
    good = {
        o["kind"]: o
        for o in render_event_listener(
            namespace=GATEWAY_NS,
            gateway_class=ns.team_namespace_gateway_class,
            issuer="pathcreators-local-ca",
            prefix=ns.team_namespace_listener_prefix,
            event_id=event_id,
            event_slug=event_slug,
            apps_domain=cluster.apps_domain,
        )
    }

    def apply(obj: dict[str, Any]) -> tuple[int, str]:
        return as_orchestrator(
            cluster,
            "apply",
            "--server-side",
            "--field-manager=pc-e07s4-probe",
            "--force-conflicts",
            "-f",
            "-",
            stdin=json.dumps(obj),
        )

    def changed(kind: str, change: Any) -> dict[str, Any]:
        obj = copy.deepcopy(good[kind])
        change(obj)
        return obj

    for kind in good:  # control: the real shape is admitted
        code, out = apply(good[kind])
        assert code == 0, out

    refused: dict[str, dict[str, Any]] = {
        "the platform's wildcard certificate": changed(
            "Certificate",
            lambda o: (
                o["metadata"].update(name="pathcreators-wildcard"),
                o["spec"].update(secretName="pathcreators-wildcard-tls"),
            ),
        ),
        "the platform's apps certificate": changed(
            "Certificate", lambda o: o["metadata"].update(name="pathcreators-apps")
        ),
        "a listener for grafana.<zone>": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"][0].update(hostname=f"grafana.{zone}"),
        ),
        "a certificate for grafana.<zone>": changed(
            "Certificate", lambda o: o["spec"].update(dnsNames=[f"grafana.{zone}"])
        ),
        "a certificate into the platform's TLS secret": changed(
            "Certificate", lambda o: o["spec"].update(secretName="pathcreators-wildcard-tls")
        ),
        "a listener serving the platform's TLS secret": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"][0]["tls"]["certificateRefs"][0].update(
                name="pathcreators-wildcard-tls"
            ),
        ),
        "another issuer": changed(
            "Certificate",
            lambda o: o["spec"]["issuerRef"].update(name="pathcreators-selfsigned"),
        ),
        "another GatewayClass": changed(
            "Gateway", lambda o: o["spec"].update(gatewayClassName="elsewhere")
        ),
        "the shared Gateway itself": changed(
            "Gateway", lambda o: o["metadata"].update(name="pathcreators")
        ),
        "a Gateway with its own addresses": changed(
            "Gateway", lambda o: o["spec"].update(addresses=[{"value": "203.0.113.9"}])
        ),
        "a Gateway with a second listener": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"].append(
                {**o["spec"]["listeners"][0], "name": "http", "protocol": "HTTP", "port": 80}
            ),
        ),
        "a Gateway with backend TLS": changed(
            "Gateway",
            lambda o: o["spec"].update(
                backendTLS={"clientCertificateRef": {"name": "pathcreators-wildcard-tls"}}
            ),
        ),
        "a listener with TLS options": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"][0]["tls"].update(options={"example.org/x": "y"}),
        ),
        "a listener for other route kinds": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"][0]["allowedRoutes"].update(
                kinds=[{"group": "gateway.networking.k8s.io", "kind": "TLSRoute"}]
            ),
        ),
        "a Gateway outside the shared client policy": changed(
            "Gateway", lambda o: o["metadata"]["labels"].pop("pathcreators.io/edge")
        ),
        "routes from any team namespace": changed(
            "Gateway",
            lambda o: o["spec"]["listeners"][0]["allowedRoutes"]["namespaces"]["selector"][
                "matchLabels"
            ].pop("pathcreators.io/event"),
        ),
        "another event's name": changed(
            "Gateway",
            lambda o: o["metadata"]["labels"].update({"pathcreators.io/event": str(uuid.uuid4())}),
        ),
    }
    for what, obj in refused.items():
        code, out = apply(obj)
        assert code != 0, f"admitted {what}: {out}"
        assert "denied request" in out or "forbidden" in out.lower(), (what, out)
    for name in ("pathcreators-wildcard", "pathcreators-apps"):
        code, out = as_orchestrator(cluster, "-n", GATEWAY_NS, "delete", "certificate", name)
        assert code != 0, out
        assert "forbidden" in out.lower(), out
    code, out = as_orchestrator(
        cluster, "-n", GATEWAY_NS, "delete", "gateway", good["Gateway"]["metadata"]["name"]
    )
    assert code != 0, out  # not even its own: deleting listeners is the event close's job

    # A Gateway of the shared class anywhere but the shared Gateway's namespace is refused for
    # everyone, cluster-admin included (it would be merged onto the platform's load balancer).
    # The admin's server-side dry run passes RBAC, so only admission can say no.
    elsewhere = copy.deepcopy(good["Gateway"])
    elsewhere["metadata"]["namespace"] = SYSTEM_NS
    elsewhere["metadata"]["name"] = f"{PREFIX}elsewhere"
    done = kubectl("apply", "--dry-run=server", "-f", "-", stdin=json.dumps(elsewhere), check=False)
    assert done.returncode != 0, done.stdout
    assert "denied request" in done.stderr or "forbidden" in done.stderr.lower(), done.stderr


class Watcher:
    """Polls the team page's deploy status while a workflow runs: what the team sees."""

    def __init__(self, client: AuthHarness, team_id: str) -> None:
        self.client, self.team_id = client, team_id
        self.seen: list[str] = []
        self._task: asyncio.Task[None] | None = None

    async def _poll(self) -> None:
        while True:
            response = await send(self.client, "GET", f"/api/deployments/teams/{self.team_id}")
            state = response.json()["state"]
            if not self.seen or self.seen[-1] != state:
                self.seen.append(state)
            await asyncio.sleep(0.3)

    def __enter__(self) -> Watcher:
        self._task = asyncio.get_running_loop().create_task(self._poll())
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._task is not None
        self._task.cancel()


async def test_demo_a_push_puts_our_app_live(
    cluster: Cluster,
    auth: AuthHarness,
    people: People,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # --- PathCreators: the API on a real port, verifying tokens from the fake token service --
    oidc = FakeActionsOidc().start()
    monkeypatch.setenv("PATHCREATORS_DEPLOYMENTS_OIDC_ISSUER", oidc.issuer)
    monkeypatch.setenv("PATHCREATORS_GITHUB_ORG", ORG)
    get_settings.cache_clear()
    set_verifier(None)
    sock = bound_socket()  # a free port, held from here on
    api_port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            auth.asgi, host="127.0.0.1", port=api_port, lifespan="off", log_level="warning"
        )
    )
    serving = asyncio.get_running_loop().create_task(server.serve(sockets=[sock]))
    try:
        await _demo(cluster, auth, people, tmp_path, oidc, f"http://127.0.0.1:{api_port}")
    finally:
        server.should_exit = True
        await serving
        oidc.stop()
        set_verifier(None)


async def _demo(
    cluster: Cluster,
    auth: AuthHarness,
    people: People,
    tmp_path: Path,
    oidc: FakeActionsOidc,
    api_url: str,
) -> None:
    # --- an approved team with its namespace and its repository --------------------------------
    event_id = uuid.UUID(await make_event(auth, name=EVENT_NAME))
    leader = await people(LEADER)
    team_id = uuid.UUID((await register(leader, str(event_id), "Lumen"))["id"])
    names = team_names(
        team_id=team_id,
        event_name=EVENT_NAME,
        team_name="Lumen",
        namespace_prefix=PREFIX,
        database_prefix="pc_e07s4_",
    )
    repo_name = f"pc-e07s4-lumen-{team_id.hex[:6]}"
    repo_id = int(team_id.int % 10**9) + 10**9
    async with (await _db(auth)).session() as db:
        env = TeamEnvironment(
            team_id=team_id,
            event_id=event_id,
            state="ready",
            namespace=names.namespace,
            database_name=names.database,
        )
        db.add(env)
        db.add(
            TeamRepository(
                team_id=team_id,
                event_id=event_id,
                name=repo_name,
                github_id=repo_id,
                full_name=f"{ORG}/{repo_name}",
                requested_at=datetime.now(UTC),
            )
        )
        await db.commit()
        env_id = env.id
    spec = EnvironmentSpec(
        environment_id=env_id,
        team_id=team_id,
        event_id=event_id,
        team_name="Lumen",
        event_name=EVENT_NAME,
        namespace=names.namespace,
        database_name=names.database,
    )
    ctx = ReconcileContext(spec=spec, attempt=1, database=await _db(auth))

    # --- the orchestrator (least privilege): the namespace, then the web address --------------
    await NamespaceReconciler(cluster.api, cluster.namespace_settings).reconcile(ctx)
    web = WebAddressReconciler(
        cluster.api,
        DeploymentSettings(
            deployments_cluster_issuer="pathcreators-local-ca",
            deployments_apps_public_port=HTTPS_PORT,
            deployments_listener_wait_seconds=20,
        ),
        cluster.namespace_settings,
    )
    # As the orchestrator would: retry while the Gateway isn't serving it yet (the certificate
    # is being issued). Nothing is recorded until it is.
    result = None
    for _ in range(6):
        error: ReconcileError | None = None
        try:
            result = await web.reconcile(ctx)
        except ReconcileError as exc:
            error = exc
        if error is None:
            break
        assert error.retryable, error.message
        assert "isn't served yet" in error.message
        async with (await _db(auth)).session() as db:
            pending = await db.get(TeamEnvironment, env_id)
            assert pending is not None
            assert pending.app_url is None
    assert result is not None, "the Gateway never served the team's address"
    async with (await _db(auth)).session() as db:
        event_slug = (await db.get(Event, event_id)).slug  # type: ignore[union-attr]
    assert event_slug == EVENT_NAME
    host = result.details["host"]
    assert host == f"lumen.{event_slug}.{cluster.apps_domain}"
    await admission_refuses_what_isnt_a_per_event_listener(cluster, event_id, event_slug)
    # The team's database Secret belongs to the database part (E07.S1, not exercised here): an
    # empty one, so the template's page runs without a database.
    kubectl(
        "-n",
        names.namespace,
        "create",
        "secret",
        "generic",
        "team-db",
        "--from-literal=database_url=",
        "--from-literal=ca.crt=",
    )

    page = await send(leader, "GET", f"/api/deployments/teams/{team_id}")
    assert page.json()["state"] == "never_deployed"
    assert page.json()["app_url"] == f"https://{host}:{HTTPS_PORT}"

    # --- what GitHub would hand the run: the deploy kubeconfig and the variables ---------------
    token = await cluster.api.create_token(names.namespace, "deploy", seconds=3600, audiences=None)
    api_server, api_ca = await cluster.api.server()
    deploy_kc = deploy_kubeconfig(
        server=api_server, ca_b64=api_ca, namespace=names.namespace, token=token
    )
    secrets = {"PC_KUBECONFIG": deploy_kc}
    variables = {
        "PC_IMAGE": f"127.0.0.1:{REGISTRY_PORT}/{IMAGE_PATH}/{repo_name}",
        "PC_IMAGE_PULL": f"k3d-{CLUSTER}-registry:5000/{IMAGE_PATH}/{repo_name}",
        "PC_TEAM": "lumen",
        "PC_NAMESPACE": names.namespace,
        "PC_APP_HOST": host,
        "PC_API_URL": api_url,
    }
    repo = tmp_path / "repo"
    shutil.copytree(TEMPLATE, repo)
    git(repo, "init", "-q", "-b", "main")
    run_number = 0

    pushed = "0" * 40  # GitHub's "before" for the first push

    async def push(sha: str) -> WorkflowRun:
        nonlocal run_number, pushed
        run_number += 1
        claims = RunClaims(
            repository=f"{ORG}/{repo_name}", repository_id=repo_id, sha=sha, run_id=run_number
        )
        before, pushed = pushed, sha
        return await asyncio.to_thread(
            run_workflow,
            repo,
            secrets=secrets,
            variables=variables,
            run=claims,
            oidc=oidc,
            before=before,
        )

    def assert_succeeded(run: WorkflowRun) -> None:
        assert run.status == "success", run.log
        assert (
            "PathCreators knows: started" in run.step("Tell PathCreators a deploy started").output
        )
        assert (
            "No passwords or keys found"
            in run.step("Check that no passwords or keys are in the code").output
        )
        assert "PathCreators knows: succeeded" in run.step("Tell PathCreators how it went").output
        assert deploy_kc not in run.log
        assert token not in run.log

    # 1. The first push: the template's page, live over HTTPS with a certificate from the local CA.
    first = commit(repo, "Start from the PathCreators template")
    assert_succeeded(await push(first))
    body = await fetch_https(host, cluster.ca_file, expect="Hello from lumen")
    assert "No database connected yet" in body
    cert = peer_certificate(host, cluster.ca_file)
    assert ("DNS", f"*.{EVENT_NAME}.{cluster.apps_domain}") in cert["subjectAltName"]

    # 2. The demo: change the homepage, push, watch it go green, and see the change live.
    marker = f"Our first change, {uuid.uuid4().hex[:8]}"
    page_html = repo / "app" / "page.html"
    page_html.write_text(
        page_html.read_text().replace(
            "<h1>Hello from $team</h1>", f"<h1>Hello from $team</h1>\n      <p>{marker}</p>"
        )
    )
    second = commit(repo, "Say hello")
    with Watcher(leader, str(team_id)) as watcher:
        assert_succeeded(await push(second))
        await asyncio.sleep(0.5)
    assert watcher.seen[0] == "live"
    assert watcher.seen[-1] == "live"
    assert "deploying" in watcher.seen, watcher.seen  # Deploying… then Live (green)
    status = (await send(leader, "GET", f"/api/deployments/teams/{team_id}")).json()
    assert status["state"] == "live"
    assert status["live"]["commit_sha"] == second
    assert [d["commit_sha"] for d in status["recent"]] == [second, first]
    assert await fetch_https(host, cluster.ca_file, expect=marker)
    deployed = kubectl(
        "-n",
        names.namespace,
        "get",
        "deployment",
        "web",
        "-o",
        "jsonpath={.spec.template.spec.containers[0].image}",
    ).stdout
    assert "@sha256:" in deployed  # by digest, never by tag

    # 3. A token committed by mistake: the scan stops the deploy, the last good version stays.
    leaked = "ghp_" + uuid.uuid4().hex + uuid.uuid4().hex[:4]
    (repo / "app" / "settings.py").write_text(f'GITHUB_TOKEN = "{leaked}"\n')
    third = commit(repo, "Add settings")
    run = await push(third)
    assert run.status == "failure"
    scan = run.step("Check that no passwords or keys are in the code")
    assert scan.code == 1
    assert "github-pat" in scan.output
    # Checked from where the last check stopped (recorded in the namespace), not BEFORE.
    assert "the commits since the last check" in scan.output, scan.output
    assert leaked not in scan.output
    assert not run.step("Build and deploy").ran
    assert "PathCreators knows: failed" in run.step("Tell PathCreators how it went").output
    status = (await send(leader, "GET", f"/api/deployments/teams/{team_id}")).json()
    assert status["state"] == "failed"
    assert status["latest"]["commit_sha"] == third
    assert status["live"]["commit_sha"] == second
    assert await fetch_https(host, cluster.ca_file, expect=marker)

    # The deploy identity can't touch the route: a team can't move its own or another address.
    kc_file = tmp_path / "deploy.kubeconfig"
    kc_file.write_text(deploy_kc)
    kc_file.chmod(0o600)
    can = kubectl(
        "auth",
        "can-i",
        "patch",
        "httproutes.gateway.networking.k8s.io",
        check=False,
        kubeconfig=str(kc_file),
    )
    assert can.stdout.strip() == "no"
    can = kubectl(
        "-n",
        GATEWAY_NS,
        "auth",
        "can-i",
        "create",
        "gateways.gateway.networking.k8s.io",
        check=False,
        kubeconfig=str(kc_file),
    )
    assert can.stdout.strip() == "no"
