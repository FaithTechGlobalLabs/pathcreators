"""Cross-namespace and cross-database isolation on the local staging stand-in (NFR-02).

Two approved teams of one event, Lumen (A) and Orbit (B), are provisioned by the real
orchestrator (namespace + database reconcilers, running as its least-privilege ServiceAccount)
into ``pc-e14s1-…`` namespaces and a TLS-only teams Postgres stand-in. Then each test plays a
team app that tries to reach the other team, the platform, the Kubernetes API and the database
server, and checks the attempt fails, with a positive control next to every refusal so a
broken probe can't pass for isolation.

E07.S1's suite (``tests/db/k8s/test_team_environments_k8s.py``) checks the same objects for
its own story; this suite is the event-scale proof: both directions, every platform Service
that exists on the shared cluster, and the database privileges an app could try to abuse.
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.integrations.kubernetes.team_namespace import deploy_kubeconfig
from pathcreators.integrations.teams_database import (
    RoleSettings,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.orchestrator.framework import Reconciler
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.runner import InProcessRunner
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.state.models import TeamEnvironment
from tests.db._auth_support import truncate
from tests.db._orchestrator_support import seed_team
from tests.isolation.conftest import DB_NS, DB_PREFIX, OUTSIDE_NS, PREFIX, Cluster, kubectl

pytestmark = pytest.mark.k8s

PLATFORM_NS = "pathcreators-system"
"""The real platform namespace on the shared cluster. Only probed, never changed."""


@dataclass
class Teams:
    a: str
    """Lumen's namespace."""
    b: str
    """Orbit's namespace."""
    a_db: str
    b_db: str
    b_web_ip: str
    a_web_ip: str
    tmp: Path
    cluster: Cluster
    orchestrator_api: Any


@pytest.fixture(scope="module")
async def teams(
    cluster: Cluster,
    migrated_database_url: str,
    app_database_url: str,
    tmp_path_factory: pytest.TempPathFactory,
) -> AsyncIterator[Teams]:
    await truncate(migrated_database_url)
    database = Database(create_async_engine(app_database_url))
    admin = TeamsDatabaseAdmin(cluster.admin_url, role_settings=RoleSettings(connection_limit=3))
    reconcilers: list[Reconciler] = [
        NamespaceReconciler(cluster.api, cluster.namespace_settings),
        DatabaseReconciler(
            cluster.api,
            admin,
            TeamsDatabaseSettings(
                teams_database_host=cluster.db_host, teams_database_ca_file=cluster.ca_file
            ),
        ),
    ]
    runner = InProcessRunner(concurrency=2, job_timeout=300)
    orchestrator = Orchestrator(
        database,
        runner,
        reconcilers,
        OrchestratorSettings(
            orchestrator_max_attempts=3,
            orchestrator_backoff_base_seconds=0.5,
            orchestrator_backoff_max_seconds=2,
            orchestrator_step_timeout_seconds=60,
            orchestrator_namespace_prefix=PREFIX,
            orchestrator_database_prefix=DB_PREFIX,
        ),
    )
    orchestrator.install()
    async with database.session() as s:
        event_id, lumen = await seed_team(s, name="Lumen")
        _, orbit = await seed_team(s, event_id=event_id, name="Orbit")
    await runner.start()
    try:
        async with database.session() as s:
            for team in (lumen, orbit):
                await orchestrator.request_provisioning(s, team)
        envs = await _settle(database, runner, (lumen, orbit))
        a, b = envs[lumen], envs[orbit]
        for ns in (a.namespace, b.namespace):
            _web_service(ns)
        _start_pods(
            probe_pod(a.namespace, "probe"),
            probe_pod(b.namespace, "probe"),
            probe_pod(a.namespace, "web", with_db_secret=False, command=LISTEN),
            probe_pod(b.namespace, "web", with_db_secret=False, command=LISTEN),
            probe_pod(OUTSIDE_NS, "probe", with_db_secret=False),
        )
        yield Teams(
            a=a.namespace,
            b=b.namespace,
            a_db=a.database_name,
            b_db=b.database_name,
            a_web_ip=_pod_ip(a.namespace, "web"),
            b_web_ip=_pod_ip(b.namespace, "web"),
            tmp=tmp_path_factory.mktemp("isolation-k8s"),
            cluster=cluster,
            orchestrator_api=cluster.api,
        )
    finally:
        await runner.stop()
        async with database.session() as s:
            names = (await s.scalars(select(TeamEnvironment.database_name))).all()
        for name in names:
            await admin.drop(database=name, role=name)
        await database.dispose()


async def _settle(
    database: Database, runner: InProcessRunner, team_ids: tuple[uuid.UUID, ...]
) -> dict[uuid.UUID, TeamEnvironment]:
    async with asyncio.timeout(180):
        while True:
            await runner.wait_idle(180)
            async with database.session() as s:
                rows = {
                    e.team_id: e
                    for e in (
                        await s.scalars(
                            select(TeamEnvironment).where(TeamEnvironment.team_id.in_(team_ids))
                        )
                    ).all()
                }
            states = {t: rows[t].state for t in team_ids if t in rows}
            if len(states) == len(team_ids) and all(
                v in ("awaiting_repo", "failed") for v in states.values()
            ):
                assert set(states.values()) == {"awaiting_repo"}, states
                return rows
            await asyncio.sleep(0.2)


# --- helpers ------------------------------------------------------------------------------

LISTEN = "nc -lk -p 8080 -e /bin/cat"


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


def _web_service(namespace: str) -> None:
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "web", "namespace": namespace},
        "spec": {"selector": {"app": "web"}, "ports": [{"port": 80, "targetPort": 8080}]},
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(service))


def _start_pods(*pods: dict[str, Any]) -> None:
    kubectl(
        "apply", "-f", "-",
        stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": list(pods)}),
    )  # fmt: skip
    for pod in pods:
        meta = pod["metadata"]
        kubectl(
            "-n", meta["namespace"], "wait", f"pod/{meta['name']}", "--for=condition=Ready",
            "--timeout=120s", timeout=150,
        )  # fmt: skip


def _pod_ip(namespace: str, pod: str) -> str:
    return kubectl("-n", namespace, "get", "pod", pod, "-o", "jsonpath={.status.podIP}").stdout


def run_in(namespace: str, pod: str, script: str, timeout: float = 30) -> tuple[int, str]:
    result = kubectl(
        "-n", namespace, "exec", pod, "--", "sh", "-c", script, check=False, timeout=timeout
    )
    return result.returncode, (result.stdout + result.stderr).strip()


def reaches(namespace: str, pod: str, host: str, port: int) -> bool:
    code, _ = run_in(namespace, pod, f"nc -z -w 3 {host} {port}")
    return code == 0


def _svc_ip(namespace: str, name: str) -> str | None:
    result = kubectl(
        "-n", namespace, "get", "svc", name, "-o", "jsonpath={.spec.clusterIP}", check=False
    )
    return result.stdout.strip() or None if result.returncode == 0 else None


def platform_targets() -> list[tuple[str, int]]:
    """Every Service port of the platform and the cluster add-ons that exists on the shared
    cluster right now (by DNS name), so a new platform Service is probed without a code
    change."""
    targets: list[tuple[str, int]] = []
    for ns in (
        PLATFORM_NS,
        "pathcreators-teams-db",
        "monitoring",
        "envoy-gateway-system",
        "cert-manager",
        "kube-system",
    ):
        listing = kubectl("-n", ns, "get", "svc", "-o", "json", check=False)
        if listing.returncode != 0:
            continue
        for svc in json.loads(listing.stdout)["items"]:
            name = svc["metadata"]["name"]
            if svc["spec"].get("clusterIP") in (None, "None"):
                continue
            if ns == "kube-system" and name == "kube-dns":
                continue  # the one allowed peer (DNS), checked separately
            for port in svc["spec"].get("ports", []):
                if port.get("protocol", "TCP") == "TCP":
                    targets.append((f"{name}.{ns}.svc.cluster.local", int(port["port"])))
    return targets


# --- cross-namespace ------------------------------------------------------------------------


async def test_controls_each_team_reaches_its_own_app_and_dns(teams: Teams) -> None:
    for ns in (teams.a, teams.b):
        assert reaches(ns, "probe", f"web.{ns}.svc.cluster.local", 80)
        code, out = run_in(ns, "probe", "nslookup kubernetes.default.svc.cluster.local")
        assert code == 0, out
    assert reaches(teams.a, "probe", teams.a_web_ip, 8080)


@pytest.mark.parametrize("direction", ["a_to_b", "b_to_a"])
async def test_pod_to_pod_and_service_across_teams_is_refused(teams: Teams, direction: str) -> None:
    src, dst, dst_ip = (
        (teams.a, teams.b, teams.b_web_ip)
        if direction == "a_to_b"
        else (teams.b, teams.a, teams.a_web_ip)
    )
    assert not reaches(src, "probe", f"web.{dst}.svc.cluster.local", 80)
    assert not reaches(src, "probe", f"web.{dst}.svc", 80)
    svc_ip = _svc_ip(dst, "web")
    assert svc_ip
    assert not reaches(src, "probe", svc_ip, 80)
    assert not reaches(src, "probe", dst_ip, 8080)
    # The other team's database secret isn't readable either: no API token to ask with.
    code, _ = run_in(src, "probe", "ls /var/run/secrets/kubernetes.io/serviceaccount/token")
    assert code != 0


async def test_a_pod_outside_team_namespaces_cant_reach_team_apps(teams: Teams) -> None:
    """Ingress is closed too, not only egress: only the Gateway's proxies get in."""
    assert not reaches(OUTSIDE_NS, "probe", teams.a_web_ip, 8080)
    assert not reaches(OUTSIDE_NS, "probe", f"web.{teams.b}.svc.cluster.local", 80)


async def test_pod_to_the_platform_and_cluster_add_ons_is_refused(teams: Teams) -> None:
    targets = platform_targets()
    names = {host for host, _ in targets}
    # The probe list really contains the platform: an empty list would prove nothing.
    for expected in ("pathcreators-api", "pathcreators-postgres", "pathcreators-redis"):
        assert f"{expected}.{PLATFORM_NS}.svc.cluster.local" in names, names
    reached = [f"{h}:{p}" for h, p in targets if reaches(teams.a, "probe", h, p)]
    assert reached == [], f"team A reached: {reached}"
    # The control: the platform's Services are live (ready endpoints), so a refusal above is
    # the network policy, not a dead target. (The platform's own default-deny refuses every
    # namespace but the Gateway's, so no probe pod can serve as a positive control here.)
    for name in ("pathcreators-api", "pathcreators-postgres", "pathcreators-redis"):
        ready = kubectl(
            "-n", PLATFORM_NS, "get", "endpointslices", "-l", f"kubernetes.io/service-name={name}",
            "-o", "jsonpath={.items[*].endpoints[?(@.conditions.ready==true)].addresses[0]}",
        ).stdout.split()  # fmt: skip
        assert ready, f"{name} has no ready endpoints: the probe would prove nothing"


async def test_pod_to_the_kubernetes_api_kubelet_and_metadata_is_refused(teams: Teams) -> None:
    c = teams.cluster
    server_ip = next(ip for n, ip in c.node_ips.items() if "server" in n)
    for ns in (teams.a, teams.b):
        assert not reaches(ns, "probe", c.api_service_ip, 443)
        assert not reaches(ns, "probe", "kubernetes.default.svc.cluster.local", 443)
        assert not reaches(ns, "probe", server_ip, 6443)
        for ip in c.node_ips.values():
            assert not reaches(ns, "probe", ip, 10250)  # kubelet
            assert not reaches(ns, "probe", ip, 80)  # node ports / the gateway's LB on the node
        assert not reaches(ns, "probe", "169.254.169.254", 80)
        code, _ = run_in(ns, "probe", "ls /var/run/secrets/kubernetes.io/serviceaccount/token")
        assert code != 0
    # The control: the API is up and reachable from a non-team namespace.
    assert reaches(OUTSIDE_NS, "probe", c.api_service_ip, 443)


async def test_deploy_identity_reaches_only_its_own_namespace(teams: Teams) -> None:
    """Team A's CI deploy credential (what the GitHub workflow gets) against team B."""
    api = teams.orchestrator_api
    token = await api.create_token(teams.a, "deploy", seconds=600, audiences=None)
    server, ca = await api.server()
    path = teams.tmp / "a-deploy.kubeconfig"
    path.write_text(deploy_kubeconfig(server=server, ca_b64=ca, namespace=teams.a, token=token))
    path.chmod(0o600)

    def can(*args: str) -> bool:
        out = kubectl("--kubeconfig", str(path), "auth", "can-i", *args, check=False).stdout
        return out.strip() == "yes"

    assert can("patch", "deployments", "-n", teams.a)  # control
    for verb, resource in (
        ("get", "pods"),
        ("get", "pods/log"),
        ("create", "deployments"),
        ("patch", "deployments"),
        ("get", "secrets"),
        ("get", "services"),
        ("create", "pods/exec"),
        ("create", "pods/portforward"),
        ("create", "serviceaccounts/token"),
    ):
        assert not can(verb, resource, "-n", teams.b), (verb, resource)
    for verb, resource, ns in (
        ("get", "secrets", PLATFORM_NS),
        ("get", "pods", PLATFORM_NS),
        ("get", "secrets", DB_NS),
        ("list", "namespaces", None),
        ("get", "nodes", None),
        ("create", "httproutes.gateway.networking.k8s.io", teams.a),
    ):
        args = (verb, resource, *(("-n", ns) if ns else ()))
        assert not can(*args), args


# --- cross-database -------------------------------------------------------------------------


def _psql(ns: str, sql: str, *, url: str = '"$DATABASE_URL"') -> tuple[int, str]:
    return run_in(ns, "probe", f'psql {url} -v ON_ERROR_STOP=1 -tAc "{sql}"')


def _url_for(db: str, own_db: str) -> str:
    return f'"$(echo "$DATABASE_URL" | sed "s#/{own_db}?#/{db}?#")"'


async def test_control_each_team_uses_its_own_database_over_tls(teams: Teams) -> None:
    for ns, db in ((teams.a, teams.a_db), (teams.b, teams.b_db)):
        code, out = _psql(ns, "SELECT current_user, current_database()")
        assert (code, out) == (0, f"{db}|{db}")
        code, out = _psql(ns, "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
        assert (code, out) == (0, "t")
    code, out = _psql(teams.b, "CREATE TABLE IF NOT EXISTS secrets_of_b (v text)")
    assert code == 0, out
    code, out = _psql(teams.b, "INSERT INTO secrets_of_b VALUES ('only-b')")
    assert code == 0, out


async def test_team_a_credentials_cant_open_team_b_or_maintenance_databases(teams: Teams) -> None:
    for target in (teams.b_db, "postgres", "template1"):
        code, out = _psql(teams.a, "SELECT 1", url=_url_for(target, teams.a_db))
        assert code != 0, f"A connected to {target}"
        assert "permission denied" in out or "not allowed" in out, out


async def test_team_a_role_has_no_way_into_team_b(teams: Teams) -> None:
    # No role attributes an app could use to get out of its own database.
    code, out = _psql(
        teams.a,
        "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls"
        " FROM pg_roles WHERE rolname = current_user",
    )
    assert (code, out) == (0, "f|f|f|f|f")
    # Not a member of B's role, and can't become it or grant it to itself.
    code, out = _psql(teams.a, f"SELECT pg_has_role(current_user, '{teams.b_db}', 'MEMBER')")
    assert (code, out) == (0, "f")
    code, out = _psql(teams.a, f'SET ROLE "{teams.b_db}"')
    assert code != 0, out
    code, out = _psql(teams.a, f'GRANT "{teams.b_db}" TO CURRENT_USER')
    assert code != 0, out
    # Can't read password hashes, create databases or roles, or read server files.
    for sql in (
        "SELECT rolpassword FROM pg_authid LIMIT 1",
        "CREATE DATABASE pc_e14s1_sneaky",
        "CREATE ROLE pc_e14s1_sneaky LOGIN",
        "SELECT pg_read_file('/var/lib/postgresql/data/pg_hba.conf')",
        "COPY (SELECT 1) TO PROGRAM 'id'",
    ):
        code, out = _psql(teams.a, sql)
        assert code != 0, f"A ran: {sql}"
    # B's table isn't visible from A's database (separate databases, not schemas).
    code, out = _psql(teams.a, "SELECT count(*) FROM pg_tables WHERE tablename = 'secrets_of_b'")
    assert (code, out) == (0, "0")


async def test_team_b_password_isnt_valid_for_team_a(teams: Teams) -> None:
    """B's credentials, if A ever saw them, work only from B's identity; and A's password with
    B's user name is refused."""
    b_password = base64.b64decode(
        kubectl(
            "-n", teams.b, "get", "secret", "team-db", "-o", "jsonpath={.data.PGPASSWORD}"
        ).stdout
    ).decode()  # fmt: skip
    a_password = base64.b64decode(
        kubectl(
            "-n", teams.a, "get", "secret", "team-db", "-o", "jsonpath={.data.PGPASSWORD}"
        ).stdout
    ).decode()  # fmt: skip
    assert a_password != b_password
    # A's password with B's role name, on B's database: refused.
    swap = (
        f"s#://{teams.a_db}:[^@]*@#://{teams.b_db}:$PGPASSWORD@#;s#/{teams.a_db}?#/{teams.b_db}?#"
    )
    code, out = run_in(
        teams.a,
        "probe",
        f'PGPASSWORD="$(echo "$DATABASE_URL" | sed "s#.*://[^:]*:\\([^@]*\\)@.*#\\1#")"; '
        f'psql "$(echo "$DATABASE_URL" | sed "{swap}")" -tAc "SELECT 1"',
    )
    assert code != 0, out
    assert "password authentication failed" in out or "permission denied" in out, out


async def test_the_database_server_isnt_reachable_from_outside_team_namespaces(
    teams: Teams,
) -> None:
    assert reaches(teams.a, "probe", teams.cluster.db_host, 5432)  # control
    assert not reaches(OUTSIDE_NS, "probe", teams.cluster.db_host, 5432)
    # Plain text and a wrong host name are refused even from a team namespace.
    code, out = run_in(
        teams.a,
        "probe",
        'psql "$(echo "$DATABASE_URL" | sed "s#sslmode=verify-full#sslmode=disable#")"'
        ' -tAc "SELECT 1"',
    )
    assert code != 0, out
    ip = _svc_ip(DB_NS, "teams-postgres")
    code, out = run_in(
        teams.a,
        "probe",
        f'psql "$(echo "$DATABASE_URL" | sed "s#@[^:]*:#@{ip}:#")" -tAc "SELECT 1"',
    )
    assert code != 0, out


@pytest.mark.xfail(
    strict=True,
    reason=(
        "E14.S1 finding F-09 (low; fix in security batch 2): the team pods policy refuses "
        "automountServiceAccountToken "
        "but not a projected serviceAccountToken volume "
        "(integrations/kubernetes/team_namespace.py:550), so a team pod can still hold an API "
        "token. Harmless on local staging (the API is a private address), but on DigitalOcean "
        "the public API endpoint is reachable until go-live G-9 adds its /32 to the egress "
        "deny list. Fix: refuse projected serviceAccountToken sources in the pods policy."
    ),
)
async def test_a_team_pod_cant_mount_an_api_token_by_projection(teams: Teams) -> None:
    pod = probe_pod(teams.a, "projected", with_db_secret=False)
    pod["spec"]["volumes"] = [
        {
            "name": "token",
            "projected": {
                "sources": [{"serviceAccountToken": {"path": "token", "expirationSeconds": 3600}}]
            },
        }
    ]
    pod["spec"]["containers"][0]["volumeMounts"] = [{"name": "token", "mountPath": "/t"}]
    result = kubectl("apply", "--dry-run=server", "-f", "-", stdin=json.dumps(pod), check=False)
    assert result.returncode != 0, "a projected API token was admitted in a team namespace"


async def test_team_logs_are_read_as_the_team_own_identity(teams: Teams) -> None:
    """E10.S2's app_logs read pods as the namespace's own ``deploy`` identity
    (``DeployTokenLogReader``): reading team A never returns team B's lines, and A's reader
    is refused B's namespace by Kubernetes itself."""
    from kubernetes.client.exceptions import ApiException

    from pathcreators.integrations.kubernetes.logs import DeployTokenLogReader

    marker = f"ONLY-B-{uuid.uuid4().hex[:8]}"
    _start_pods(
        probe_pod(teams.b, "b-only", with_db_secret=False, command=f"echo {marker}; sleep 3600")
    )
    reader = DeployTokenLogReader(teams.orchestrator_api)
    try:
        a = await reader.recent_logs(teams.a, tail_lines=50, limit_bytes=16384, max_pods=4)
        b = await reader.recent_logs(teams.b, tail_lines=50, limit_bytes=16384, max_pods=4)
        assert marker in "\n".join(c.text for c in b.logs)  # the control
        assert marker not in "\n".join(c.text for c in a.logs)
        assert "b-only" not in {p.pod for p in a.pods}
        core = await reader._core(teams.a)
        calls: list[tuple[str, tuple[str, ...]]] = [
            ("list_namespaced_pod", (teams.b,)),
            ("read_namespaced_pod_log", ("b-only", teams.b)),
            ("read_namespaced_secret", ("team-db", teams.a)),
        ]
        for method, args in calls:
            with pytest.raises(ApiException) as refused:
                getattr(core, method)(*args)
            assert refused.value.status == 403, method
    finally:
        reader.close()
