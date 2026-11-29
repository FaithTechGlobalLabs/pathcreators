"""E14.S1 isolation suite (NFR-02): teams can't reach each other at any layer.

Run it with ``just isolation`` (repo root). Four parts, one folder:

* ``test_cross_team_tokens.py`` - team A's builder token and A's signed-in members against
  team B's quota, usage, team page and APIs (in process, real Postgres);
* ``test_cross_repo.py`` - team A's builders against team B's repository on the fake GitHub
  (real git over smart HTTP, the real GitHub App client and orchestrator);
* ``test_cross_cluster_k8s.py`` - pods, the Kubernetes API and the teams database, on the
  shared local staging cluster (k3d ``pc-e01s2``), in namespaces ``pc-e14s1-…`` only;
* ``test_cross_team_context.py`` - the PathCreators MCP tools and team-page diagnostics (E10.S2).

The database fixtures are the ones every ``tests/db`` test uses (testcontainers, or
``PATHCREATORS_TEST_DATABASE_URL``). The cluster fixture is modelled on E07.S1's
(``tests/db/k8s/conftest.py``) under this story's own names, so both suites can run on the
shared cluster at once.

Cluster tests are skipped without ``PATHCREATORS_TEST_KUBECONFIG``. Set
``PATHCREATORS_ISOLATION_REQUIRE_CLUSTER=1`` (``just isolation`` and CI do) to make a missing
cluster a failure instead: an isolation suite that silently skips proves nothing.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import string
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from pathcreators.integrations.kubernetes import KubernetesApi
from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.integrations.kubernetes.team_namespace import (
    TeamNamespaceSettings,
    deploy_kubeconfig,
    render_cluster_policies,
    render_cluster_rbac,
)
from tests.db import k8s as e07s1_k8s
from tests.db.conftest import (  # noqa: F401 - pytest fixtures
    app_database_url,
    app_role,
    database_url,
    migrated_database_url,
)
from tests.db.k8s.conftest import PodTunnel, _wait_port

KUBECONFIG = os.environ.get("PATHCREATORS_TEST_KUBECONFIG")
REQUIRE_CLUSTER = os.environ.get("PATHCREATORS_ISOLATION_REQUIRE_CLUSTER") == "1"
API_PORT = os.environ.get("PC_STAGING_API_PORT", "59020")

PREFIX = "pc-e14s1-"
DB_PREFIX = "pc_e14s1_"
RUN_LABEL_KEY = "pathcreators.io/test-run"
RUN_LABEL = "pc-e14s1"
DB_NS = f"{PREFIX}teamsdb"
OUTSIDE_NS = f"{PREFIX}outside"
SYSTEM_NS = f"{PREFIX}system"
GATEWAY_NS = f"{PREFIX}gateway"
"""Stands in for ``pathcreators-gateway``: the orchestrator's listener Role lives here, so the
suite never writes into the shared Gateway's namespace."""
ORCHESTRATOR_SA = f"{PREFIX}orchestrator"
TEAMS_POSTGRES = Path(e07s1_k8s.__file__).parent / "teams_postgres.yaml"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/tests/isolation/" not in str(item.path):
            continue
        item.add_marker(pytest.mark.db)
        if item.path.name.endswith("_k8s.py"):
            item.add_marker(pytest.mark.k8s)
            if not KUBECONFIG and not REQUIRE_CLUSTER:
                item.add_marker(pytest.mark.skip(reason="PATHCREATORS_TEST_KUBECONFIG is not set"))


def kubectl(
    *args: str, stdin: str | None = None, check: bool = True, timeout: float = 120
) -> subprocess.CompletedProcess[str]:
    """kubectl against the shared cluster only (never the developer's default context)."""
    if not KUBECONFIG:
        pytest.fail("PATHCREATORS_TEST_KUBECONFIG is not set (required for the isolation suite)")
    import shutil

    exe = shutil.which("kubectl")
    assert exe, "kubectl is required for the cluster isolation tests"
    result = subprocess.run(  # noqa: S603 - fixed program, test-made arguments
        [exe, "--kubeconfig", KUBECONFIG, *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"kubectl {' '.join(args[:3])} failed: {result.stderr.strip()[:500]}")
    return result


def guard() -> None:
    server = kubectl(
        "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"
    ).stdout
    if not server.endswith(f":{API_PORT}"):
        pytest.exit(
            f"refusing: the kubeconfig points at {server}, not the shared cluster (:{API_PORT})"
        )


def namespace_settings() -> TeamNamespaceSettings:
    return TeamNamespaceSettings(
        team_namespace_extra_labels={RUN_LABEL_KEY: RUN_LABEL},
        team_namespace_policy_prefix=f"{PREFIX}team-",
        team_namespace_policy_selector={"pathcreators.io/kind": "team", RUN_LABEL_KEY: RUN_LABEL},
        team_namespace_teams_db_namespace=DB_NS,
        team_namespace_rbac_prefix=PREFIX,
        team_namespace_orchestrator_service_account=ORCHESTRATOR_SA,
        team_namespace_orchestrator_namespace=SYSTEM_NS,
        team_namespace_listener_namespace=GATEWAY_NS,
    )


def _cluster_objects() -> list[dict[str, Any]]:
    s = namespace_settings()
    return [*render_cluster_policies(s), *render_cluster_rbac(s)]


def cleanup(*, wait: bool = True) -> None:
    """Everything this suite creates: its labelled namespaces (the teams-Postgres stand-in and
    its databases go with them) and its cluster-scoped policies and roles, by name."""
    for obj in _cluster_objects():
        if obj["metadata"].get("namespace"):
            continue  # namespaced: goes with GATEWAY_NS
        kubectl(
            "delete",
            obj["kind"].lower(),
            obj["metadata"]["name"],
            "--ignore-not-found",
            check=False,
        )
    kubectl(
        "delete",
        "namespace",
        "-l",
        f"{RUN_LABEL_KEY}={RUN_LABEL}",
        f"--wait={str(wait).lower()}",
        "--timeout=180s",
        check=False,
        timeout=200,
    )


@dataclass(frozen=True)
class Cluster:
    api: KubernetesApi
    """As the orchestrator's ServiceAccount (least privilege), not as cluster-admin."""
    namespace_settings: TeamNamespaceSettings
    admin_url: str
    ca_file: str
    db_host: str
    api_service_ip: str
    node_ips: dict[str, str]


@pytest.fixture(scope="session")
def cluster(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Cluster]:
    guard()
    cleanup()  # a previous run that was killed
    for ns in (DB_NS, OUTSIDE_NS, SYSTEM_NS, GATEWAY_NS):
        kubectl("create", "namespace", ns)
        kubectl("label", "namespace", ns, f"{RUN_LABEL_KEY}={RUN_LABEL}")
    forward: PodTunnel | None = None
    try:
        password = secrets.token_hex(24)
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "teams-db-admin", "namespace": DB_NS},
            "stringData": {"password": password, "superuser": secrets.token_hex(24)},
        }
        kubectl("apply", "-f", "-", stdin=json.dumps(secret))
        manifest = string.Template(TEAMS_POSTGRES.read_text()).substitute(
            NS=DB_NS,
            RUN_LABEL_KEY=RUN_LABEL_KEY,
            RUN_LABEL=RUN_LABEL,
            ISSUER="pathcreators-local-ca",
        )
        kubectl("apply", "-f", "-", stdin=manifest)
        kubectl(
            "-n", DB_NS, "wait", "certificate/teams-postgres", "--for=condition=Ready",
            "--timeout=90s",
        )  # fmt: skip
        kubectl(
            "-n", DB_NS, "rollout", "status", "statefulset/teams-postgres", "--timeout=180s",
            timeout=200,
        )  # fmt: skip
        ca_b64 = kubectl(
            "-n", DB_NS, "get", "secret", "teams-postgres-tls", "-o", "jsonpath={.data.ca\\.crt}"
        ).stdout
        ca_file = tmp_path_factory.mktemp("teams-db") / "ca.crt"
        ca_file.write_bytes(base64.b64decode(ca_b64))
        forward = PodTunnel(str(KUBECONFIG), DB_NS, "teams-postgres-0", 5432)
        _wait_port(forward.port)

        # What `helm upgrade --install … --set mode=cluster` installs, under this suite's names.
        for obj in _cluster_objects():
            kubectl(
                "apply", "--server-side", "--field-manager=pc-e14s1-tests", "-f", "-",
                stdin=json.dumps(obj),
            )  # fmt: skip
        kubectl("-n", SYSTEM_NS, "create", "serviceaccount", ORCHESTRATOR_SA)
        token = kubectl("-n", SYSTEM_NS, "create", "token", ORCHESTRATOR_SA, "--duration=2h").stdout
        server = kubectl(
            "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"
        ).stdout
        ca = kubectl(
            "config", "view", "--raw", "--minify", "-o",
            "jsonpath={.clusters[0].cluster.certificate-authority-data}",
        ).stdout  # fmt: skip
        sa_kubeconfig = tmp_path_factory.mktemp("orchestrator") / "kubeconfig"
        sa_kubeconfig.write_text(
            deploy_kubeconfig(server=server, ca_b64=ca, namespace=SYSTEM_NS, token=token.strip())
        )
        sa_kubeconfig.chmod(0o600)
        api = DynamicKubernetesApi.from_settings(
            KubernetesSettings(
                kubernetes_kubeconfig=str(sa_kubeconfig),
                kubernetes_expected_server=f":{API_PORT}",
            )
        )
        nodes = kubectl(
            "get", "nodes", "-o",
            'jsonpath={range .items[*]}{.metadata.name} {.status.addresses[0].address}{"\\n"}{end}',
        ).stdout  # fmt: skip
        yield Cluster(
            api=api,
            namespace_settings=namespace_settings(),
            admin_url=(
                f"postgresql://teams_admin:{password}@127.0.0.1:{forward.port}/postgres"
                f"?sslmode=verify-full&sslrootcert={ca_file}"
            ),
            ca_file=str(ca_file),
            db_host=f"teams-postgres.{DB_NS}.svc.cluster.local",
            api_service_ip=kubectl(
                "get", "svc", "kubernetes", "-n", "default", "-o", "jsonpath={.spec.clusterIP}"
            ).stdout,
            node_ips={
                line.split()[0]: line.split()[1] for line in nodes.splitlines() if line.strip()
            },
        )
    finally:
        if forward is not None:
            forward.close()
        cleanup(wait=False)
