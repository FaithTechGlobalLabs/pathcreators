"""The story demo, automated (E07.S5: DATA-02, DATA-03, D-08, HOST-01..04).

An approved team gets its namespace, its own database on the TLS-only teams server and its web
address from the orchestrator's real parts (E07.S1, E07.S4). Its repository is the starter
template, and the template's own ``.github/workflows/deploy.yml`` runs on this machine, step by
step, as GitHub would run it, with nothing but the namespace's deploy kubeconfig.

1. **First push: the app saves a record.** The ``migrate`` init container creates the table
   (``migrations/001_create_visits.sql``) before the app starts; a visit to
   ``https://lumen.pc-e07s5.apps.<zone>`` is stored in the team's database. The pod got its
   credentials only from Secret ``team-db`` and connects with ``sslmode=verify-full``.
2. **Redeploy: the record reads back.** A new version (new page, a ``/first`` address) is
   rolled out; it reads the very row the first version wrote.
3. **A migration adds a column before the new version rolls out.**
   ``002_add_visit_page.sql`` adds ``visits.page``; the new code writes it, so it could not
   serve without it. The new pod's ``migrate`` step ran it and finished before the app
   container started, while the previous version kept serving; old rows keep their data.
4. **A migration the team's role may not run** (``CREATE EXTENSION``) fails the deploy within
   seconds with the reason and a hint, and the Deployment is rolled back; the previous version
   stays live, nothing is half-done.
5. **A ``git revert``** of that and of the column change deploys: the older code starts on a
   database a newer version migrated.
6. **The database stopped** (over 120 % of its limit, no connections): a deploy still puts the
   new version live, with a warning that migrations weren't checked; its page says "database
   unavailable" instead of the app not starting.
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import ssl
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx2 as httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.integrations.kubernetes.team_namespace import deploy_kubeconfig
from pathcreators.integrations.teams_database import (
    RoleSettings,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileContext, ReconcileError
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.web_address import WebAddressReconciler
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.orchestrator.state.names import team_names
from tests.db._auth_support import truncate
from tests.db._orchestrator_support import seed_team
from tests.db.app_database.conftest import (
    CLUSTER,
    HTTPS_PORT,
    IMAGE_PATH,
    ISSUER,
    PREFIX,
    REGISTRY_PORT,
    Cluster,
    kubectl,
)
from tests.fakes.actions import RunClaims, WorkflowRun, run_workflow

TEMPLATE = Path(__file__).resolve().parents[4] / "templates" / "team-repo"
EVENT_SLUG = "pc-e07s5"
ORG = "pc-e07s5-org"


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


def edit(path: Path, old: str, new: str) -> None:
    content = path.read_text()
    assert old in content, f"{path.name}: {old!r} not found"
    path.write_text(content.replace(old, new, 1))


async def fetch(
    host: str, ca_file: Path, path: str, *, expect: str, within: float = 90, status: int = 200
) -> str:
    """GET https://host:<gateway port><path>, trusting only the local CA, until ``expect``
    shows (Envoy picks up a new route or endpoint within seconds)."""
    context = ssl.create_default_context(cafile=str(ca_file))
    url = f"https://{host}:{HTTPS_PORT}{path}"
    deadline = asyncio.get_running_loop().time() + within
    last = ""
    async with httpx.AsyncClient(verify=context, timeout=10) as client:
        while True:
            try:
                response = await client.get(url)
                last = f"{response.status_code} {response.text[:300]}"
                if response.status_code == status and expect in response.text:
                    return response.text
            except httpx.HTTPError as exc:
                last = repr(exc)
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError(f"{url} never served {expect!r}; last: {last}")
            await asyncio.sleep(2)


def live_pod(namespace: str) -> dict[str, Any]:
    """The ready pod of the Deployment's current revision."""
    revision = kubectl(
        "-n",
        namespace,
        "get",
        "deployment",
        "web",
        "-o",
        "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}",
    ).stdout
    sets = json.loads(kubectl("-n", namespace, "get", "replicasets", "-o", "json").stdout)["items"]
    [current] = [
        rs
        for rs in sets
        if rs["metadata"]["annotations"].get("deployment.kubernetes.io/revision") == revision
    ]
    hash_ = current["metadata"]["labels"]["pod-template-hash"]
    pods = json.loads(
        kubectl(
            "-n", namespace, "get", "pods", "-l", f"pod-template-hash={hash_}", "-o", "json"
        ).stdout
    )["items"]
    [pod] = [p for p in pods if p["metadata"].get("deletionTimestamp") is None]
    return dict(pod)


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def test_demo_our_app_keeps_its_data_and_migrates_before_rolling_out(
    cluster: Cluster, migrated_database_url: str, app_database_url: str, tmp_path: Path
) -> None:
    await truncate(migrated_database_url)
    database = Database(create_async_engine(app_database_url))
    admin = TeamsDatabaseAdmin(cluster.admin_url, role_settings=RoleSettings(connection_limit=3))
    try:
        await _demo(cluster, database, admin, tmp_path)
    finally:
        await database.dispose()


async def _demo(
    cluster: Cluster, database: Database, admin: TeamsDatabaseAdmin, tmp_path: Path
) -> None:
    # --- an approved team; the orchestrator's parts, as its least-privilege ServiceAccount ----
    async with database.session() as s:
        event_id, team_id = await seed_team(s, name="Lumen")
        await s.execute(
            text("UPDATE events SET slug = :slug WHERE id = :id"),
            {"slug": EVENT_SLUG, "id": event_id},
        )
        await s.commit()
    names = team_names(
        team_id=team_id,
        event_name=EVENT_SLUG,
        team_name="Lumen",
        namespace_prefix=PREFIX,
        database_prefix="pc_e07s5_",
    )
    ns = names.namespace
    async with database.session() as s:
        env = TeamEnvironment(
            team_id=team_id,
            event_id=event_id,
            state="provisioning",
            namespace=ns,
            database_name=names.database,
        )
        s.add(env)
        await s.commit()
        env_id = env.id
    spec = EnvironmentSpec(
        environment_id=env_id,
        team_id=team_id,
        event_id=event_id,
        team_name="Lumen",
        event_name=EVENT_SLUG,
        namespace=ns,
        database_name=names.database,
    )
    ctx = ReconcileContext(spec=spec, attempt=1, database=database)
    await NamespaceReconciler(cluster.api, cluster.namespace_settings).reconcile(ctx)
    db_part = DatabaseReconciler(
        cluster.api,
        admin,
        TeamsDatabaseSettings(
            teams_database_host=cluster.db_host, teams_database_ca_file=cluster.db_ca_file
        ),
    )
    db_result = await db_part.reconcile(ctx)
    assert db_result.details["tls"] == "verify-full"
    assert db_result.db_secret_ref == f"{ns}/team-db"
    web = WebAddressReconciler(
        cluster.api,
        DeploymentSettings(
            deployments_cluster_issuer=ISSUER,
            deployments_apps_public_port=HTTPS_PORT,
            deployments_listener_wait_seconds=20,
        ),
        cluster.namespace_settings,
    )
    host = ""
    for _ in range(6):  # as the orchestrator would, while the certificate is being issued
        try:
            host = (await web.reconcile(ctx)).details["host"]
            break
        except ReconcileError as exc:
            if not exc.retryable:
                raise
    assert host == f"lumen.{EVENT_SLUG}.{cluster.apps_domain}", "the Gateway never served it"

    # The team's database password lives only in the namespace Secret (never in the repo).
    def secret_value(key: str) -> str:
        raw = kubectl(
            "-n", ns, "get", "secret", "team-db", "-o", f"jsonpath={{.data.{key}}}"
        ).stdout.strip()
        return base64.b64decode(raw).decode()

    password = secret_value("PGPASSWORD")
    assert len(password) >= 32
    # verify-full against the CA in the same Secret; the teams server refuses plain text.
    assert "sslmode=verify-full&sslrootcert=/etc/team-db/ca.crt" in secret_value("database_url")

    # --- what GitHub would hand the run --------------------------------------------------------
    token = await cluster.api.create_token(ns, "deploy", seconds=3600, audiences=None)
    api_server, api_ca = await cluster.api.server()
    deploy_kc = deploy_kubeconfig(server=api_server, ca_b64=api_ca, namespace=ns, token=token)
    repo_name = f"pc-e07s5-lumen-{team_id.hex[:6]}"
    secrets = {"PC_KUBECONFIG": deploy_kc}
    variables = {
        "PC_IMAGE": f"127.0.0.1:{REGISTRY_PORT}/{IMAGE_PATH}/{repo_name}",
        "PC_IMAGE_PULL": f"k3d-{CLUSTER}-registry:5000/{IMAGE_PATH}/{repo_name}",
        "PC_TEAM": "lumen",
        "PC_APP_HOST": host,
    }
    repo = tmp_path / "repo"
    shutil.copytree(TEMPLATE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    git(repo, "init", "-q", "-b", "main")
    pushed = "0" * 40
    run_number = 0

    async def push(sha: str) -> WorkflowRun:
        nonlocal pushed, run_number
        run_number += 1
        claims = RunClaims(
            repository=f"{ORG}/{repo_name}", repository_id=1, sha=sha, run_id=run_number
        )
        before, pushed = pushed, sha
        run = await asyncio.to_thread(
            run_workflow,
            repo,
            secrets=secrets,
            variables=variables,
            run=claims,
            oidc=None,
            before=before,
        )
        for secret in (deploy_kc, token, password):
            assert secret not in run.log
        return run

    def migrate_log(pod: dict[str, Any]) -> str:
        return kubectl("-n", ns, "logs", pod["metadata"]["name"], "-c", "migrate").stdout

    async def team_db(sql: str) -> list[Any]:
        async with admin.connect(names.database) as conn:
            return list(await conn.fetch(sql))

    ca = cluster.local_ca_file

    # 1. First push: the table is created before the app starts, and a visit is saved. -------
    first = commit(repo, "Start from the PathCreators template")
    run = await push(first)
    assert run.status == "success", run.log
    body = await fetch(host, ca, "/", expect="This page has been visited")
    assert "Hello from lumen" in body
    pod = live_pod(ns)
    assert "Running migrations/001_create_visits.sql" in migrate_log(pod)
    # Credentials only from the team-db Secret: no literal value in the pod spec.
    spec_text = json.dumps(pod["spec"])
    assert password not in spec_text
    for container in [*pod["spec"]["initContainers"], *pod["spec"]["containers"]]:
        container_env = {e["name"]: e for e in container.get("env", [])}
        assert container_env["DATABASE_URL"]["valueFrom"]["secretKeyRef"]["name"] == "team-db"
    rows = await team_db("SELECT id, at FROM visits ORDER BY id")
    assert rows, "the visit wasn't saved"
    first_id, first_at = rows[0]["id"], rows[0]["at"]
    owner = await team_db("SELECT tableowner FROM pg_tables WHERE tablename = 'visits'")
    assert owner[0]["tableowner"] == names.database  # the team's role, not the platform's

    # 2. Redeploy a new version: it reads back the record the first version saved. ------------
    edit(
        repo / "app/main.py",
        """        else:
            self.send("text/plain; charset=utf-8", "Not found\\n", status=404)""",
        """        elif self.path == "/first":
            con = connect()
            try:
                row = con.run("SELECT id, at FROM visits ORDER BY id LIMIT 1")[0]
            finally:
                con.close()
            text = f"first visit {row[0]} at {row[1].isoformat()}\\n"
            self.send("text/plain; charset=utf-8", text)
        else:
            self.send("text/plain; charset=utf-8", "Not found\\n", status=404)""",
    )
    second = commit(repo, "Show our first visit")
    run = await push(second)
    assert run.status == "success", run.log
    body = await fetch(host, ca, "/first", expect="first visit")
    assert body.strip() == f"first visit {first_id} at {first_at.isoformat()}"
    pod = live_pod(ns)
    assert "The database is up to date (1 migrations)." in migrate_log(pod)

    # 3. A migration adds a column; the new code needs it; it runs before the rollout. --------
    (repo / "migrations/002_add_visit_page.sql").write_text(
        "-- Which page each visit was to.\n"
        "ALTER TABLE visits ADD COLUMN IF NOT EXISTS page text NOT NULL DEFAULT '/';\n"
    )
    main = repo / "app/main.py"
    edit(
        main,
        'con.run("INSERT INTO visits DEFAULT VALUES")',
        "con.run(\"INSERT INTO visits (page) VALUES ('/')\")",
    )
    edit(main, '"SELECT count(*) FROM visits"', "\"SELECT count(*) FROM visits WHERE page = '/'\"")
    edit(
        main,
        'counter = f"This page has been visited {visits} times."',
        'counter = f"The home page has been visited {visits} times."',
    )
    old_pod = live_pod(ns)["metadata"]["name"]
    third = commit(repo, "Remember which page each visit was to")
    run = await push(third)
    assert run.status == "success", run.log
    await fetch(host, ca, "/", expect="The home page has been visited")
    pod = live_pod(ns)
    assert pod["metadata"]["name"] != old_pod
    assert "Running migrations/002_add_visit_page.sql" in migrate_log(pod)
    [migrate] = pod["status"]["initContainerStatuses"]
    [app] = pod["status"]["containerStatuses"]
    assert migrate["state"]["terminated"]["exitCode"] == 0
    finished = ts(migrate["state"]["terminated"]["finishedAt"])
    started = ts(app["state"]["running"]["startedAt"])
    assert finished <= started, "the app started before its migration finished"
    [applied] = await team_db(
        "SELECT applied_at FROM schema_migrations WHERE name = '002_add_visit_page.sql'"
    )
    created = ts(pod["metadata"]["creationTimestamp"])
    assert created.timestamp() - 1 <= applied["applied_at"].timestamp() <= started.timestamp() + 1
    rows = await team_db("SELECT id, at, page FROM visits ORDER BY id")
    assert (rows[0]["id"], rows[0]["at"], rows[0]["page"]) == (first_id, first_at, "/")
    assert await fetch(host, ca, "/first", expect=f"first visit {first_id} ")

    # 4. A migration the team may not run: refused quickly, the previous version stays live. --
    (repo / "migrations/003_add_crypto.sql").write_text(
        "CREATE EXTENSION IF NOT EXISTS pgcrypto;\n"
    )
    serving_image = kubectl(
        "-n",
        ns,
        "get",
        "deployment",
        "web",
        "-o",
        "jsonpath={.spec.template.spec.containers[0].image}",
    ).stdout
    fourth = commit(repo, "Add pgcrypto")
    began = time.monotonic()
    run = await push(fourth)
    took = time.monotonic() - began
    assert run.status == "failure"
    out = run.step("Build and deploy").output
    assert "A database migration failed, so the new version didn't start" in out, out
    assert "migrations/003_add_crypto.sql failed, so nothing in it was kept" in out
    assert "permission denied" in out
    assert "What to do:" in out
    assert took < 150, f"waited {took:.0f}s: the failure should be noticed, not timed out"
    assert "Rolled back to the previous version." in out
    image_now = kubectl(
        "-n",
        ns,
        "get",
        "deployment",
        "web",
        "-o",
        "jsonpath={.spec.template.spec.containers[0].image}",
    ).stdout
    assert image_now == serving_image  # the failing version no longer retries
    await fetch(host, ca, "/", expect="The home page has been visited")
    ready = kubectl(
        "-n",
        ns,
        "get",
        "pod",
        pod["metadata"]["name"],
        "-o",
        'jsonpath={.status.conditions[?(@.type=="Ready")].status}',
    ).stdout
    assert ready == "True"  # the previous version's pod, still serving
    names_applied = [
        r["name"] for r in await team_db("SELECT name FROM schema_migrations ORDER BY 1")
    ]
    assert names_applied == ["001_create_visits.sql", "002_add_visit_page.sql"]

    # 5. git revert (of the broken file and of the column change): the older code deploys. ----
    git(repo, "revert", "--no-edit", fourth, third)
    reverted = git(repo, "rev-parse", "HEAD")
    run = await push(reverted)
    assert run.status == "success", run.log
    await fetch(host, ca, "/", expect="This page has been visited")
    pod = live_pod(ns)
    assert (
        "A newer version of the app ran migrations 002_add_visit_page.sql on this database;"
        " continuing" in migrate_log(pod)
    )
    assert await fetch(host, ca, "/first", expect=f"first visit {first_id} ")

    # 6. The database stops (over 120 %: no connections). A deploy still goes live, warns. -----
    state, _ = await admin.enforce_size(
        database=names.database, role=names.database, limit_mb=1, previous=None
    )
    assert state.value == "stopped"
    edit(repo / "app/page.html", "<h1>Hello from $team</h1>", "<h1>Hello again from $team</h1>")
    sixth = commit(repo, "Say hello again")
    run = await push(sixth)
    assert run.status == "success", run.log
    out = run.step("Build and deploy").output
    assert "::warning::Your app is live, but it couldn't reach its database" in out, out
    body = await fetch(host, ca, "/", expect="Hello again from lumen", status=503)
    assert "The database is unavailable right now." in body
    assert "MIGRATIONS NOT CHECKED" in migrate_log(live_pod(ns))
