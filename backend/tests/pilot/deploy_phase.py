"""Daniel's deploys and the broken-build incident on the k3d local-staging stand-in (E15.S2.T2,
plan §6): only with ``PATHCREATORS_TEST_KUBECONFIG`` (the cluster fixture of ``tests/db/deploy``).

Lamplight's namespace and web address are built on the cluster by the orchestrator's real parts
(as the orchestrator's least-privilege ServiceAccount), then the template's own deploy workflow
runs as GitHub would run it (``tests/fakes/actions``), with nothing but the namespace's deploy
kubeconfig and an OIDC token naming Lamplight's repository:

1. The first push goes live at ``https://lamplight.<event>.apps.<zone>`` (local CA).
2. A push that commits a token: the secret scan stops it before the build; the team page shows
   the failure; the first version keeps serving.
3. A push whose new version can't start (its migration step crashes): the rollout fails, the
   workflow rolls back, the team page shows the failure; the first version keeps serving.

The environments phase ran on the in-memory Kubernetes API (smoke-run parts); for this phase the
team's ``team_environments.namespace`` points at the cluster namespace, and is put back after.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.integrations.kubernetes.team_namespace import deploy_kubeconfig
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileContext, ReconcileError
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.web_address import WebAddressReconciler
from pathcreators.orchestrator.state.names import team_names
from tests.db.deploy.conftest import CLUSTER, HTTPS_PORT, IMAGE_PATH, PREFIX, REGISTRY_PORT, kubectl
from tests.db.deploy.test_push_to_live import TEMPLATE, commit, fetch_https, git
from tests.db.test_teams_api import ok
from tests.fakes.actions import RunClaims, WorkflowRun, run_workflow
from tests.pilot.journey import step
from tests.pilot.personas import DANIEL, LENA
from tests.pilot.timeline import utcnow

SCAN = "Check that no passwords or keys are in the code"


async def deploys_and_broken_build(world: Any) -> None:
    cluster, oidc, tl = world.cluster, world.oidc, world.timeline
    team_id, event_id = uuid.UUID(world.team_id), uuid.UUID(world.event_id)
    env = (
        await world.sql(
            "SELECT id, namespace, database_name FROM team_environments WHERE team_id = :t",
            t=team_id,
        )
    )[0]
    repo_row = (
        await world.sql(
            "SELECT name, github_id, full_name FROM team_repositories WHERE team_id = :t",
            t=team_id,
        )
    )[0]
    names = team_names(
        team_id=team_id,
        event_name="Pilot Build Night",
        team_name="Lamplight",
        namespace_prefix=PREFIX,
        database_prefix="pc_e15s2_",
    )
    world.timeline.notes["deploy_namespace"] = names.namespace
    await world.sql(
        "UPDATE team_environments SET namespace = :n WHERE id = :id", n=names.namespace, id=env.id
    )
    try:
        await _run(world, cluster, oidc, tl, team_id, event_id, env, repo_row, names)
    finally:
        await world.sql(
            "UPDATE team_environments SET namespace = :n WHERE id = :id",
            n=env.namespace,
            id=env.id,
        )


async def _run(
    world: Any,
    cluster: Any,
    oidc: Any,
    tl: Any,
    team_id: uuid.UUID,
    event_id: uuid.UUID,
    env: Any,
    repo_row: Any,
    names: Any,
) -> None:
    spec = EnvironmentSpec(
        environment_id=env.id,
        team_id=team_id,
        event_id=event_id,
        team_name="Lamplight",
        event_name="Pilot Build Night",
        namespace=names.namespace,
        database_name=env.database_name,
    )
    ctx = ReconcileContext(spec=spec, attempt=1, database=world.database)
    async with step(world, "orchestrator", "deploy", "namespace and web address on k3d"):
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
        result = None
        for _ in range(8):
            try:
                result = await web.reconcile(ctx)
                break
            except ReconcileError as error:
                if not error.retryable:
                    raise
        assert result is not None, "the Gateway never served Lamplight's address"
        host = result.details["host"]
        # No team database on the cluster (the teams DB stand-in is on this machine): an empty
        # team-db Secret, so the template's page runs and says no database is connected.
        kubectl(
            "-n", names.namespace, "create", "secret", "generic", "team-db",
            "--from-literal=database_url=", "--from-literal=ca.crt=",
        )  # fmt: skip
        tl.observe("orchestrator", f"Lamplight's web address: https://{host}:{HTTPS_PORT}")

    lena = await world.as_(LENA.email)
    daniel = await world.as_(DANIEL.email)
    token = await cluster.api.create_token(names.namespace, "deploy", seconds=3600, audiences=None)
    api_server, api_ca = await cluster.api.server()
    deploy_kc = deploy_kubeconfig(
        server=api_server, ca_b64=api_ca, namespace=names.namespace, token=token
    )
    variables = {
        "PC_IMAGE": f"127.0.0.1:{REGISTRY_PORT}/{IMAGE_PATH}/{repo_row.name}",
        "PC_IMAGE_PULL": f"k3d-{CLUSTER}-registry:5000/{IMAGE_PATH}/{repo_row.name}",
        "PC_TEAM": "lamplight",
        "PC_NAMESPACE": names.namespace,
        "PC_APP_HOST": host,
        "PC_API_URL": world.s.api,
    }
    repo = world.s.run / "lamplight-repo"
    shutil.copytree(TEMPLATE, repo)
    git(repo, "init", "-q", "-b", "main")
    state: dict[str, Any] = {"run": 0, "pushed": "0" * 40}

    async def push(sha: str) -> WorkflowRun:
        run_id: int = state["run"] + 1
        before: str = state["pushed"]
        state["run"], state["pushed"] = run_id, sha
        claims = RunClaims(
            repository=repo_row.full_name,
            repository_id=repo_row.github_id,
            sha=sha,
            run_id=run_id,
        )
        run = await asyncio.to_thread(
            run_workflow,
            repo,
            secrets={"PC_KUBECONFIG": deploy_kc},
            variables=variables,
            run=claims,
            oidc=oidc,
            before=before,
        )
        assert deploy_kc not in run.log
        assert token not in run.log
        return run

    async def page() -> dict[str, Any]:
        out: dict[str, Any] = await ok(daniel, "GET", f"/api/deployments/teams/{team_id}")
        return out

    async with step(world, DANIEL.key, "deploy", "first push goes live"):
        first = commit(repo, "Start from the PathCreators template")
        run = await push(first)
        assert run.status == "success", run.log[-2000:]
        body = await fetch_https(host, cluster.ca_file, expect="Hello from lamplight")
        live = await page()
        assert live["state"] == "live", live
        tl.observe(
            DANIEL.key, f"Team page after the first push: {live['state']} at {live['app_url']}"
        )
        assert "No database connected yet" in body

    incident = tl.incident("broken_build")
    async with step(world, DANIEL.key, "deploy", "push a commit with a leaked token"):
        leaked = "ghp_" + uuid.uuid4().hex + uuid.uuid4().hex[:4]  # made up here, never real
        (repo / "app" / "settings.py").write_text(f'GITHUB_TOKEN = "{leaked}"\n')
        second = commit(repo, "Add settings")
        run = await push(second)
        assert run.status == "failure"
        scan = run.step(SCAN)
        assert scan.code == 1, scan.output
        assert "github-pat" in scan.output, scan.output
        assert leaked not in run.log
        assert not run.step("Build and deploy").ran
        status = await page()
        assert status["state"] == "failed", status
        assert status["live"]["commit_sha"] == first
        assert await fetch_https(host, cluster.ca_file, expect="Hello from lamplight")
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = (
            "the workflow's secret scan (before the build); the team page shows Failed with the "
            "previous version live"
        )
        said = re.sub(r"\x1b\[[0-9;]*m", "", scan.output).strip().splitlines()[-1]
        tl.observe(DANIEL.key, f"Scan said: {said[:160]}")

    async with step(world, DANIEL.key, "deploy", "remove the token, push a version that crashes"):
        (repo / "app" / "settings.py").unlink()
        # The token is still in history: Daniel rewrites the last commit away (the scan's
        # advice), then breaks the migration step so the new version can't start.
        git(repo, "reset", "-q", "--hard", first)
        state["pushed"] = first
        migrate = repo / "app" / "migrate.py"
        # A slip at the top of the migration step: it exits with an error before anything else,
        # so the new pods never start (the init container fails) and the workflow rolls back.
        migrate.write_text("raise SystemExit('broken on purpose')\n" + migrate.read_text())
        third = commit(repo, "Tidy the migrations")
        run = await push(third)
        assert run.status == "failure", run.log[-1500:]
        deploy = run.step("Build and deploy")
        assert deploy.ran
        status = await page()
        assert status["state"] == "failed", status
        assert status["live"]["commit_sha"] == first, status
        assert await fetch_https(host, cluster.ca_file, expect="Hello from lamplight")
        tl.observe(
            DANIEL.key,
            "Rollout failed: "
            + next(
                (line for line in deploy.output.splitlines() if "::error::" in line),
                deploy.output.strip().splitlines()[-1] if deploy.output.strip() else "",
            )[:200],
        )

    async with step(world, DANIEL.key, "deploy", "fix it and push again"):
        git(repo, "reset", "-q", "--hard", first)
        state["pushed"] = first
        page_html = repo / "app" / "page.html"
        marker = f"Prayer wall, {uuid.uuid4().hex[:6]}"
        page_html.write_text(
            page_html.read_text().replace(
                "<h1>Hello from $team</h1>", f"<h1>Hello from $team</h1>\n      <p>{marker}</p>"
            )
        )
        fourth = commit(repo, "Prayer wall heading")
        run = await push(fourth)
        assert run.status == "success", run.log[-2000:]
        assert await fetch_https(host, cluster.ca_file, expect=marker)
        status = await page()
        assert status["state"] == "live", status
        assert status["live"]["commit_sha"] == fourth, status
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = (
        "Daniel dropped the leaked token from history and fixed the crashing version; the next "
        "push went live. The first version served throughout."
    )
    incident.evidence = {
        "host": host,
        "deploys": [d.get("state") for d in (status.get("recent") or [])],
        "lena_sees": (await ok(lena, "GET", f"/api/deployments/teams/{team_id}"))["state"],
        "at": datetime.now(UTC).isoformat(),
    }


__all__ = ["Path", "deploys_and_broken_build"]
