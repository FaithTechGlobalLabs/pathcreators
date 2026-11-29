"""E07.S1 on the local staging stand-in: real namespaces on k3d, real databases on a TLS-only
teams Postgres, driven by the orchestrator with its real reconcilers.

The story demo is ``test_demo_teams_reach_awaiting_repo_while_one_fails``: three approved
teams are provisioned at once; one hits two injected cluster errors and retries, one fails on
every attempt and gives up, and the third is never held up. Then the isolation checks from the
spike's ``verify.sh`` run against what the orchestrator built (HOST-03, HOST-04, DATA-01,
DATA-03).

The approval trigger itself (``team.approved`` through the outbox, ``orchestrator/
subscribers.py``) is covered end to end in ``tests/db/test_team_environment_outbox.py``; here
the tests call the same entry points directly. The orchestrator runs as its own least-privilege
ServiceAccount throughout (``conftest.py``).
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.integrations.kubernetes import KubernetesApi, KubernetesError, Manifest, ObjectRef
from pathcreators.integrations.kubernetes.team_namespace import deploy_kubeconfig
from pathcreators.integrations.teams_database import (
    RoleSettings,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.runner import InProcessRunner
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from tests.db._auth_support import truncate
from tests.db._orchestrator_support import seed_team
from tests.db.k8s.conftest import OUTSIDE_NS, PREFIX, Cluster, kubectl

pytestmark = pytest.mark.k8s

MANAGER = audit.Actor.user(uuid.uuid4())


@dataclass
class FlakyApi:
    """The real client, with injected 503s for chosen namespaces."""

    real: KubernetesApi
    failures: dict[str, int | None] = field(default_factory=dict)
    """namespace -> applies that fail (None: every one)."""
    raised: dict[str, int] = field(default_factory=dict)

    def _target(self, manifest: Manifest) -> str | None:
        meta = manifest.get("metadata", {})
        target = meta["name"] if manifest["kind"] == "Namespace" else meta.get("namespace")
        return None if target is None else str(target)

    async def apply(self, manifest: Manifest) -> Manifest:
        ns = self._target(manifest)
        if ns in self.failures:
            left = self.failures[ns]
            if left is None or left > 0:
                if left is not None:
                    self.failures[ns] = left - 1
                self.raised[ns] = self.raised.get(ns, 0) + 1
                raise KubernetesError(503, "ServiceUnavailable", "injected failure")
        return await self.real.apply(manifest)

    async def create(self, manifest: Manifest) -> bool:
        return await self.real.create(manifest)

    async def get(self, ref: ObjectRef) -> Manifest | None:
        return await self.real.get(ref)

    async def list_objects(
        self, api_version: str, kind: str, *, namespace: str | None = None, labels: str = ""
    ) -> list[Manifest]:
        return await self.real.list_objects(api_version, kind, namespace=namespace, labels=labels)

    async def delete(self, ref: ObjectRef) -> bool:
        return await self.real.delete(ref)

    async def create_token(
        self, namespace: str, service_account: str, *, seconds: int, audiences: list[str] | None
    ) -> str:
        return await self.real.create_token(
            namespace, service_account, seconds=seconds, audiences=audiences
        )

    async def server(self) -> tuple[str, str | None]:
        return await self.real.server()


@dataclass
class World:
    cluster: Cluster
    database: Database
    orchestrator: Orchestrator
    runner: InProcessRunner
    api: FlakyApi
    admin: TeamsDatabaseAdmin
    db_reconciler: DatabaseReconciler
    teams: dict[str, uuid.UUID]
    tmp: Path

    async def env(self, name: str) -> tuple[TeamEnvironment, dict[str, TeamEnvironmentPart]]:
        async with self.database.session() as s:
            env = (
                await s.scalars(
                    select(TeamEnvironment).where(TeamEnvironment.team_id == self.teams[name])
                )
            ).one()
            parts = (
                await s.scalars(
                    select(TeamEnvironmentPart).where(TeamEnvironmentPart.environment_id == env.id)
                )
            ).all()
            return env, {p.part: p for p in parts}

    async def settle(self, within: float = 120) -> dict[str, str]:
        async with asyncio.timeout(within):
            while True:
                await self.runner.wait_idle(within)
                states = {n: (await self.env(n))[0].state for n in self.teams}
                if all(s in ("awaiting_repo", "failed") for s in states.values()):
                    return states
                await asyncio.sleep(0.2)


@pytest.fixture(scope="module")
async def world(
    cluster: Cluster,
    migrated_database_url: str,
    app_database_url: str,
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[World]:
    await truncate(migrated_database_url)
    database = Database(create_async_engine(app_database_url))
    api = FlakyApi(cluster.api)
    admin = TeamsDatabaseAdmin(cluster.admin_url, role_settings=RoleSettings(connection_limit=3))
    db_reconciler = DatabaseReconciler(
        api,
        admin,
        TeamsDatabaseSettings(
            teams_database_host=cluster.db_host, teams_database_ca_file=cluster.ca_file
        ),
    )
    settings = OrchestratorSettings(
        orchestrator_max_attempts=3,
        orchestrator_backoff_base_seconds=0.5,
        orchestrator_backoff_max_seconds=2,
        orchestrator_step_timeout_seconds=60,
        orchestrator_namespace_prefix=PREFIX,
        orchestrator_database_prefix="pc_e07s1_",
    )
    runner = InProcessRunner(concurrency=3, job_timeout=300)
    orchestrator = Orchestrator(
        database,
        runner,
        [NamespaceReconciler(api, cluster.namespace_settings), db_reconciler],
        settings,
    )
    orchestrator.install()
    teams: dict[str, uuid.UUID] = {}
    async with database.session() as s:
        event_id, teams["Lumen"] = await seed_team(s, name="Lumen")
        for name in ("Orbit", "Broken"):
            _, teams[name] = await seed_team(s, event_id=event_id, name=name)
    world = World(
        cluster,
        database,
        orchestrator,
        runner,
        api,
        admin,
        db_reconciler,
        teams,
        tmp_path_factory.mktemp("k8s"),
    )
    await runner.start()
    try:
        yield world
    finally:
        await runner.stop()
        async with database.session() as s:
            names = (await s.scalars(select(TeamEnvironment.database_name))).all()
        for name in names:
            await admin.drop(database=name, role=name)
        await database.dispose()


# --- helpers ------------------------------------------------------------------------------


def probe_pod(
    namespace: str, name: str, *, with_db_secret: bool = True, command: str = "sleep 3600"
) -> dict[str, Any]:
    """A pod a team app could run: restricted Pod Security, the teams pool, no API token."""
    container: dict[str, Any] = {
        "name": "probe",
        "image": "postgres:16-alpine",
        "imagePullPolicy": "IfNotPresent",
        "command": ["sh", "-c", command],
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 70,
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "seccompProfile": {"type": "RuntimeDefault"},
        },
    }
    pod: dict[str, Any] = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": {"app": name}},
        "spec": {
            "nodeSelector": {"pathcreators.io/pool": "teams"},
            "tolerations": [
                {"key": "pathcreators.io/pool", "value": "teams", "effect": "NoSchedule"}
            ],
            "terminationGracePeriodSeconds": 1,
            "containers": [container],
        },
    }
    if with_db_secret:
        container["env"] = [
            {
                "name": "DATABASE_URL",
                "valueFrom": {"secretKeyRef": {"name": "team-db", "key": "database_url"}},
            }
        ]
        container["volumeMounts"] = [
            {"name": "team-db", "mountPath": "/etc/team-db", "readOnly": True}
        ]
        pod["spec"]["volumes"] = [{"name": "team-db", "secret": {"secretName": "team-db"}}]
    return pod


def start_pods(*pods: dict[str, Any]) -> None:
    kubectl(
        "apply",
        "-f",
        "-",
        stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": list(pods)}),
    )
    for pod in pods:
        meta = pod["metadata"]
        kubectl(
            "-n",
            meta["namespace"],
            "wait",
            f"pod/{meta['name']}",
            "--for=condition=Ready",
            "--timeout=120s",
            timeout=150,
        )


def run_in(namespace: str, pod: str, script: str, timeout: float = 30) -> tuple[int, str]:
    result = kubectl(
        "-n", namespace, "exec", pod, "--", "sh", "-c", script, check=False, timeout=timeout
    )
    return result.returncode, (result.stdout + result.stderr).strip()


def reaches(namespace: str, pod: str, host: str, port: int) -> bool:
    code, _ = run_in(namespace, pod, f"nc -z -w 3 {host} {port}")
    return code == 0


def secret_value(namespace: str, key: str) -> str:
    raw = kubectl(
        "-n",
        namespace,
        "get",
        "secret",
        "team-db",
        "-o",
        f"jsonpath={{.data.{key.replace('.', chr(92) + '.')}}}",
    ).stdout
    return base64.b64decode(raw).decode()


# --- the demo -----------------------------------------------------------------------------


async def test_demo_teams_reach_awaiting_repo_while_one_fails(world: World) -> None:
    from pathcreators.orchestrator.state.names import team_names

    ns = {
        n: team_names(
            team_id=t,
            event_name="Test event",
            team_name=n,
            namespace_prefix=PREFIX,
            database_prefix="pc_e07s1_",
        ).namespace
        for n, t in world.teams.items()
    }
    world.api.failures = {ns["Orbit"]: 2, ns["Broken"]: None}  # Orbit: 2 errors; Broken: always

    async with world.database.session() as s:
        for team_id in world.teams.values():
            await world.orchestrator.request_provisioning(s, team_id)
    states = await world.settle()

    assert states == {"Lumen": "awaiting_repo", "Orbit": "awaiting_repo", "Broken": "failed"}
    lumen_env, lumen = await world.env("Lumen")
    _, orbit = await world.env("Orbit")
    broken_env, broken = await world.env("Broken")
    assert lumen_env.namespace == ns["Lumen"]
    assert world.api.raised[ns["Orbit"]] == 2  # it retried through two errors
    # Lumen was never held up by Orbit's retries.
    assert lumen["database"].succeeded_at < orbit["namespace"].succeeded_at  # type: ignore[operator]
    assert broken["namespace"].state == "failed"
    assert broken["database"].state == "pending"  # never tried without its namespace
    assert broken_env.last_error is not None
    assert "503" in broken_env.last_error
    assert lumen_env.db_secret_ref == f"{ns['Lumen']}/team-db"

    # The cluster recovers; the event manager clicks Retry.
    world.api.failures.clear()
    async with world.database.session() as s:
        await world.orchestrator.retry(s, world.teams["Broken"], actor=MANAGER)
    states = await world.settle()
    assert states["Broken"] == "awaiting_repo"


async def test_namespace_objects(world: World) -> None:
    env, _ = await world.env("Lumen")
    ns = json.loads(kubectl("get", "namespace", env.namespace, "-o", "json").stdout)
    labels = ns["metadata"]["labels"]
    assert labels["pathcreators.io/team"] == str(world.teams["Lumen"])
    assert labels["pathcreators.io/team-routes"] == "allowed"
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"
    assert ns["metadata"]["annotations"]["pathcreators.io/db"] == env.database_name
    kinds = kubectl(
        "-n",
        env.namespace,
        "get",
        "resourcequota,limitrange,networkpolicy,serviceaccount,role,rolebinding,secret",
        "-o",
        "jsonpath={range .items[*]}{.kind}/{.metadata.name} {end}",
    ).stdout.split()
    for expected in (
        "ResourceQuota/team",
        "LimitRange/team",
        "NetworkPolicy/default-deny",
        "NetworkPolicy/allow-teams-db",
        "ServiceAccount/deploy",
        "RoleBinding/deploy",
        "RoleBinding/pathcreators-orchestrator",
        "Secret/team-db",
    ):
        assert expected in kinds
    for sa in ("default", "deploy"):
        mount = kubectl(
            "-n", env.namespace, "get", "sa", sa, "-o", "jsonpath={.automountServiceAccountToken}"
        ).stdout
        assert mount == "false"
    assert "sslmode=verify-full" in secret_value(env.namespace, "database_url")
    assert secret_value(env.namespace, "ca.crt").startswith("-----BEGIN CERTIFICATE-----")


async def test_rerun_is_idempotent(world: World) -> None:
    env, _ = await world.env("Lumen")
    before = kubectl("-n", env.namespace, "get", "networkpolicy,role,sa", "-o", "name").stdout
    password = secret_value(env.namespace, "PGPASSWORD")
    async with world.database.session() as s:
        await world.orchestrator.reprovision(s, world.teams["Lumen"], "namespace", actor=MANAGER)
    await world.settle()
    async with world.database.session() as s:
        await world.orchestrator.reprovision(s, world.teams["Lumen"], "database", actor=MANAGER)
    await world.settle()
    assert (
        kubectl("-n", env.namespace, "get", "networkpolicy,role,sa", "-o", "name").stdout == before
    )
    assert secret_value(env.namespace, "PGPASSWORD") == password
    assert (await world.env("Lumen"))[0].state == "awaiting_repo"


# --- isolation (the spike's verify.sh, against what the orchestrator built) --------------


@pytest.fixture(scope="module")
async def pods(world: World) -> dict[str, str]:
    a, _ = await world.env("Lumen")
    b, _ = await world.env("Orbit")
    web = probe_pod(b.namespace, "web", with_db_secret=False, command="nc -lk -p 8080 -e /bin/cat")
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "web", "namespace": b.namespace},
        "spec": {"selector": {"app": "web"}, "ports": [{"port": 80, "targetPort": 8080}]},
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(service))
    start_pods(
        probe_pod(a.namespace, "probe"),
        probe_pod(b.namespace, "probe"),
        web,
        probe_pod(OUTSIDE_NS, "probe", with_db_secret=False),
    )
    web_ip = kubectl(
        "-n", b.namespace, "get", "pod", "web", "-o", "jsonpath={.status.podIP}"
    ).stdout
    return {"a": a.namespace, "b": b.namespace, "web_ip": web_ip}


async def test_network_isolation(world: World, pods: dict[str, str]) -> None:
    a, b = pods["a"], pods["b"]
    c = world.cluster
    server_ip = next(ip for n, ip in c.node_ips.items() if "server" in n)
    agent_ip = next(ip for n, ip in c.node_ips.items() if "agent" in n)
    # Controls: B reaches its own web Service; A resolves names.
    assert reaches(b, "probe", f"web.{b}.svc.cluster.local", 80)
    code, out = run_in(a, "probe", "nslookup kubernetes.default.svc.cluster.local")
    assert code == 0, out
    # A can't reach B's Service or pod, the platform, the API server, kubelet or metadata.
    assert not reaches(a, "probe", f"web.{b}.svc.cluster.local", 80)
    assert not reaches(a, "probe", pods["web_ip"], 8080)
    assert not reaches(
        a, "probe", "pathcreators-postgres.pathcreators-system.svc.cluster.local", 5432
    )
    assert not reaches(a, "probe", "pathcreators-redis.pathcreators-system.svc.cluster.local", 6379)
    assert not reaches(a, "probe", c.api_service_ip, 443)
    assert not reaches(a, "probe", server_ip, 6443)
    assert not reaches(a, "probe", agent_ip, 10250)
    assert not reaches(a, "probe", "169.254.169.254", 80)
    # A reaches the teams database; a pod outside team namespaces doesn't.
    assert reaches(a, "probe", c.db_host, 5432)
    assert not reaches(OUTSIDE_NS, "probe", c.db_host, 5432)
    # No Kubernetes API token in team pods.
    code, _ = run_in(a, "probe", "ls /var/run/secrets/kubernetes.io/serviceaccount/token")
    assert code != 0


async def test_database_isolation_and_tls(world: World, pods: dict[str, str]) -> None:
    a, b = pods["a"], pods["b"]
    b_env, _ = await world.env("Orbit")
    code, out = run_in(
        a,
        "probe",
        'psql "$DATABASE_URL" -tAc "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"',
    )
    assert (code, out) == (0, "t")
    code, out = run_in(
        a,
        "probe",
        'psql "$DATABASE_URL" -c "CREATE TABLE visits (n int); INSERT INTO visits VALUES (1)"',
    )
    assert code == 0, out
    # A's credentials on B's database and on the maintenance database: refused.
    a_env, _ = await world.env("Lumen")
    for target in (b_env.database_name, "postgres"):
        swap = f"s#/{a_env.database_name}?#/{target}?#"
        code, out = run_in(
            a, "probe", f'psql "$(echo "$DATABASE_URL" | sed "{swap}")" -c "SELECT 1"'
        )
        assert code != 0
        assert "permission denied" in out, out
    # Plain text is refused, and the certificate is checked against the host name.
    code, out = run_in(
        a,
        "probe",
        'psql "$(echo "$DATABASE_URL" | sed "s#sslmode=verify-full#sslmode=disable#")"'
        ' -c "SELECT 1"',
    )
    assert code != 0
    assert "no encryption" in out or "reject" in out
    ip = kubectl(
        "-n", "pc-e07s1-teamsdb", "get", "svc", "teams-postgres", "-o", "jsonpath={.spec.clusterIP}"
    ).stdout
    code, out = run_in(
        a, "probe", f'psql "$(echo "$DATABASE_URL" | sed "s#@[^:]*:#@{ip}:#")" -c "SELECT 1"'
    )
    assert code != 0
    assert "does not match" in out or "certificate" in out
    # B's own app reads its own database.
    code, out = run_in(b, "probe", 'psql "$DATABASE_URL" -tAc "SELECT current_user"')
    assert (code, out) == (0, b_env.database_name)


async def test_deploy_identity_is_namespace_scoped(world: World, pods: dict[str, str]) -> None:
    a, b = pods["a"], pods["b"]
    token = await world.cluster.api.create_token(a, "deploy", seconds=600, audiences=None)
    server, ca = await world.cluster.api.server()
    path = world.tmp / "deploy.kubeconfig"
    path.write_text(deploy_kubeconfig(server=server, ca_b64=ca, namespace=a, token=token))
    path.chmod(0o600)

    def can(*args: str) -> bool:
        out = kubectl("--kubeconfig", str(path), "auth", "can-i", *args, check=False).stdout.strip()
        return out == "yes"

    assert can("create", "deployments", "-n", a)
    assert can("patch", "deployments", "-n", a)
    assert can("get", "pods/log", "-n", a)
    for forbidden in (
        ("list", "pods", "-n", b),
        ("create", "deployments", "-n", b),
        ("list", "namespaces"),
        ("get", "secrets", "-n", a),
        ("create", "pods/exec", "-n", a),
        ("create", "roles", "-n", a),
        ("create", "rolebindings", "-n", a),
        ("delete", "networkpolicies", "-n", a),
        ("delete", "resourcequotas", "-n", a),
        ("create", "httproutes.gateway.networking.k8s.io", "-n", a),
        ("get", "pods", "-n", "pathcreators-system"),
        ("escalate", "roles", "-n", a),
        ("bind", "roles", "-n", a),
        ("impersonate", "serviceaccounts", "-n", a),
        ("create", "serviceaccounts/token", "-n", a),
    ):
        assert not can(*forbidden), forbidden


async def test_admission_and_quota(world: World) -> None:
    env, _ = await world.env("Lumen")
    ns = env.namespace

    def refused(obj: dict[str, Any], words: str) -> None:
        result = kubectl("apply", "-f", "-", stdin=json.dumps(obj), check=False)
        assert result.returncode != 0, f"{obj['kind']} was accepted"
        assert words in result.stderr, result.stderr

    svc: dict[str, Any] = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "x", "namespace": ns},
    }
    # Even cluster-admin (these tests) can't: admission, not RBAC.
    refused(
        {
            **svc,
            "spec": {
                "type": "ExternalName",
                "externalName": "pathcreators-api.pathcreators-system.svc",
            },
        },
        "ExternalName",
    )
    refused({**svc, "spec": {"ports": [{"port": 80}], "externalIPs": ["10.0.0.9"]}}, "externalIPs")
    refused({**svc, "spec": {"type": "LoadBalancer", "ports": [{"port": 80}]}}, "exceeded quota")
    off_pool = probe_pod(ns, "offpool", with_db_secret=False)
    del off_pool["spec"]["nodeSelector"]
    refused(off_pool, "teams node pool")
    privileged = probe_pod(ns, "priv", with_db_secret=False)
    privileged["spec"]["containers"][0]["securityContext"] = {"privileged": True}
    refused(privileged, "PodSecurity")
    big = probe_pod(ns, "big", with_db_secret=False)
    big["spec"]["containers"][0]["resources"] = {"limits": {"memory": "2Gi"}}
    refused(big, "maximum memory")


async def test_size_limit_and_maintenance(world: World, pods: dict[str, str]) -> None:
    a = pods["a"]
    team = world.teams["Lumen"]
    async with world.database.session() as s:
        await s.execute(
            update(TeamEnvironment)
            .where(TeamEnvironment.team_id == team)
            .values(database_size_limit_mb=4)
        )
        await s.commit()
    await world.db_reconciler.check_sizes(world.orchestrator)  # the periodic job
    env, _ = await world.env("Lumen")
    assert env.database_size_state == "stopped"  # an empty database is ~7 MB, > 120 % of 4
    code, out = run_in(a, "probe", 'psql "$DATABASE_URL" -c "SELECT 1"')
    assert code != 0
    assert "too many connections" in out

    # The console asks; the worker's job runs it (under the team's lock).
    await maintain(world, team, "cleanup")
    assert (await world.env("Lumen"))[0].database_size_state == "cleanup"
    code, out = run_in(a, "probe", 'psql "$DATABASE_URL" -c "INSERT INTO visits VALUES (2)"')
    assert code == 0, out

    # 100-120 % of the limit: read-only after the window, not stopped.
    env, _ = await world.env("Lumen")
    size = await world.admin.size_bytes(env.database_name)
    assert size is not None
    await set_limit(world, team, size // (1024 * 1024))
    await maintain(world, team, "end")
    assert (await world.env("Lumen"))[0].database_size_state == "read_only"
    code, out = run_in(a, "probe", 'psql "$DATABASE_URL" -c "INSERT INTO visits VALUES (3)"')
    assert code != 0
    assert "read-only transaction" in out
    code, out = run_in(a, "probe", 'psql "$DATABASE_URL" -tAc "SELECT count(*) FROM visits"')
    assert (code, out) == (0, "2")  # reads still work

    # Compaction runs as a job, also on a locked database.
    await maintain(world, team, "compact")
    env, _ = await world.env("Lumen")
    assert env.database_maintenance_error is None
    await set_limit(world, team, None)  # back to the default (1 GB)
    await maintain(world, team, "check")
    assert (await world.env("Lumen"))[0].database_size_state == "ok"


async def set_limit(world: World, team: uuid.UUID, limit: int | None) -> None:
    async with world.database.session() as s:
        await s.execute(
            update(TeamEnvironment)
            .where(TeamEnvironment.team_id == team)
            .values(database_size_limit_mb=limit)
        )
        await s.commit()


async def maintain(world: World, team: uuid.UUID, action: str) -> None:
    async with world.database.session() as s:
        await service.request_maintenance(s, team, action, actor=MANAGER)
    await world.orchestrator.reconcile_team(team)
    env, _ = await world.env(next(n for n, t in world.teams.items() if t == team))
    assert env.database_maintenance_action is None
    assert env.database_maintenance_error is None, env.database_maintenance_error


async def test_reprovision_repairs_a_deleted_database(world: World, pods: dict[str, str]) -> None:
    b = pods["b"]
    env, _ = await world.env("Orbit")
    await world.admin.drop(database=env.database_name, role=env.database_name)
    code, _ = run_in(b, "probe", 'psql "$DATABASE_URL" -c "SELECT 1"')
    assert code != 0
    async with world.database.session() as s:
        await world.orchestrator.reprovision(s, world.teams["Orbit"], "database", actor=MANAGER)
    await world.settle()
    code, out = run_in(b, "probe", 'psql "$DATABASE_URL" -tAc "SELECT current_database()"')
    assert (code, out) == (0, env.database_name)  # same Secret, same password, working again


# --- the orchestrator's own identity is least privilege -----------------------------------


async def test_orchestrator_cannot_leave_team_namespaces(world: World) -> None:
    """Everything above ran as the orchestrator's ServiceAccount. Here it tries what a
    compromised worker would."""
    api = world.cluster.api
    env, _ = await world.env("Lumen")
    team_ns = env.namespace

    async def forbidden(call: Any, *, by_policy: bool = False) -> None:
        with pytest.raises(KubernetesError) as err:
            await call
        assert err.value.status in (403, 422), (err.value.status, err.value.message)
        if by_policy:  # RBAC alone would allow it; the scope policy is what stops it
            assert "may only change team namespaces" in err.value.message, err.value.message

    # No Secrets outside its team's database Secret.
    await forbidden(api.get(ObjectRef("v1", "Secret", "pathcreators-app", "pathcreators-system")))
    for system_secret in await_list(kubectl("-n", "kube-system", "get", "secrets", "-o", "name")):
        await forbidden(api.get(ObjectRef("v1", "Secret", system_secret, "kube-system")))
        break
    await forbidden(api.get(ObjectRef("v1", "Secret", "other", team_ns)))
    # No workloads, anywhere, including team namespaces.
    pod = probe_pod(team_ns, "sneaky", with_db_secret=False)
    await forbidden(api.apply(pod))
    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "sneaky", "namespace": team_ns},
        "spec": {
            "selector": {"matchLabels": {"app": "x"}},
            "template": {"metadata": {"labels": {"app": "x"}}, "spec": pod["spec"]},
        },
    }
    await forbidden(api.apply(deployment))
    # Tokens only for its teams' deploy identities.
    await forbidden(api.create_token("kube-system", "default", seconds=600, audiences=None))
    await forbidden(api.create_token(team_ns, "default", seconds=600, audiences=None))
    assert await api.create_token(team_ns, "deploy", seconds=600, audiences=None)
    # Its RoleBinding and bind rights don't reach outside team namespaces (scope policy).
    escape = {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": "escape", "namespace": OUTSIDE_NS},
        "subjects": [
            {
                "kind": "ServiceAccount",
                "name": "pc-e07s1-orchestrator",
                "namespace": "pc-e07s1-system",
            }
        ],
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "ClusterRole",
            "name": "pc-e07s1-team-admin",
        },
    }
    await forbidden(api.create(escape), by_policy=True)
    # It can't turn another namespace into a team namespace, delete one, or make an unlabelled one.
    relabel = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": OUTSIDE_NS,
            "labels": dict(world.cluster.namespace_settings.team_namespace_policy_selector),
        },
    }
    await forbidden(api.apply(relabel), by_policy=True)
    await forbidden(api.delete(ObjectRef("v1", "Namespace", OUTSIDE_NS)), by_policy=True)
    await forbidden(
        api.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "pc-e07s1-x"}})
    )
    # A team pod can't ask for an API token either.
    token_pod = probe_pod(team_ns, "token", with_db_secret=False)
    token_pod["spec"]["automountServiceAccountToken"] = True
    result = kubectl("apply", "-f", "-", stdin=json.dumps(token_pod), check=False)
    assert result.returncode != 0
    assert "no Kubernetes API token" in result.stderr


def await_list(result: Any) -> list[str]:
    return [line.split("/", 1)[1] for line in result.stdout.split() if "/" in line]


async def test_withdrawn_team_gives_its_environment_back(world: World) -> None:
    """Last: the leader withdraws Orbit before the event. The namespace and the database go,
    then the row."""
    env, _ = await world.env("Orbit")
    team = world.teams["Orbit"]
    async with world.database.session() as s:
        await s.execute(
            text("UPDATE teams SET status = 'withdrawn', withdrawn_at = now() WHERE id = :t"),
            {"t": team},
        )
        await service.request_removal(s, team)  # the team.withdrawn subscriber
        await s.commit()
    await world.orchestrator.reconcile_team(team)
    async with world.database.session() as s:
        left = (
            await s.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team))
        ).one_or_none()
    assert left is None
    assert await world.admin.size_bytes(env.database_name) is None  # database dropped
    phase = kubectl(
        "get", "namespace", env.namespace, "-o", "jsonpath={.status.phase}", check=False
    )
    assert phase.returncode != 0 or phase.stdout == "Terminating"
