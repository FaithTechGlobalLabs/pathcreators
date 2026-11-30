"""The "our app uses its own database" demo on the shared local staging cluster (k3d
``pc-e01s2``), E07.S5.

Runs only with ``PATHCREATORS_TEST_KUBECONFIG`` pointing at that cluster's kubeconfig::

    k3d kubeconfig get pc-e01s2 > .run/pc-e01s2.kubeconfig
    PATHCREATORS_TEST_KUBECONFIG=$PWD/.run/pc-e01s2.kubeconfig \
        just backend::test tests/db/app_database

It puts together what E07.S1 (the team's namespace and database, on a TLS-only teams Postgres
stand-in) and E07.S4 (the web address and the template's deploy workflow, run on this machine
as GitHub would) proved separately. Everything it creates is scoped to the run and removed
afterwards, even on failure:

* namespaces ``pc-e07s5-…`` only (the team, the teams-Postgres stand-in, the orchestrator's),
  labelled ``pathcreators.io/test-run=pc-e07s5``; the stand-in's databases die with it;
* the team admission policies and the orchestrator's RBAC under test names (``pc-e07s5-…``);
  the policies select only this run's namespaces and match only its ServiceAccount;
* in the shared Gateway's namespace, the event's ``pc-e07s5-apps-…`` Gateway, Certificate
  and certificate Secret, the ``pc-e07s5-orchestrator-listeners`` Role and RoleBinding and the
  listeners policy's ConfigMap ``pc-e07s5-team-orchestrator-listeners``;
* images ``pc-e07s5/…`` in the local Docker image store (and in the k3d registry, if it allows
  deletes);
* a tunnel to the stand-in on a free 127.0.0.1 port chosen at runtime.

The orchestrator's parts run as ServiceAccount ``pc-e07s5-system/pc-e07s5-orchestrator`` with
a short-lived token; the workflow has nothing but the namespace's deploy kubeconfig. The admin
kubeconfig only sets up, checks and cleans up. A kubeconfig whose server isn't the shared
cluster's API port (59020) is refused.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import string
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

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
from tests.db.k8s.conftest import PodTunnel, _wait_port

KUBECONFIG = os.environ.get("PATHCREATORS_TEST_KUBECONFIG")
API_PORT = os.environ.get("PC_STAGING_API_PORT", "59020")
HTTPS_PORT = int(os.environ.get("PC_STAGING_HTTPS_PORT", "59023"))
REGISTRY_PORT = int(os.environ.get("PC_STAGING_REGISTRY_PORT", "59021"))
CLUSTER = os.environ.get("PC_STAGING_CLUSTER", "pc-e01s2")
PREFIX = "pc-e07s5-"
RUN_LABEL_KEY = "pathcreators.io/test-run"
RUN_LABEL = "pc-e07s5"
DB_NS = f"{PREFIX}teamsdb"
SYSTEM_NS = f"{PREFIX}system"
ORCHESTRATOR_SA = f"{PREFIX}orchestrator"
GATEWAY_NS = "pathcreators-gateway"
GATEWAY = "pathcreators"
LISTENER_PREFIX = f"{PREFIX}apps-"
IMAGE_PATH = "pc-e07s5"
ISSUER = "pathcreators-local-ca"
TEAMS_POSTGRES = Path(__file__).resolve().parent.parent / "k8s" / "teams_postgres.yaml"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/tests/db/app_database/" in str(item.path):
            item.add_marker(pytest.mark.k8s)
            if not KUBECONFIG:
                item.add_marker(pytest.mark.skip(reason="PATHCREATORS_TEST_KUBECONFIG is not set"))


def kubectl(
    *args: str,
    stdin: str | None = None,
    check: bool = True,
    kubeconfig: str | None = None,
    timeout: float = 240,
) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("kubectl")
    assert exe, "kubectl is required for the k8s tests"
    env = {**os.environ, "KUBECONFIG": str(kubeconfig or KUBECONFIG)}
    result = subprocess.run(  # noqa: S603
        [exe, *args],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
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


def gateway_value(path: str) -> str:
    return kubectl(
        "-n", GATEWAY_NS, "get", "gateway", GATEWAY, "-o", f"jsonpath={path}"
    ).stdout.strip()


def _registry_cleanup() -> None:
    """This run's images: from the k3d registry if it allows deletes, and locally."""
    import httpx2 as httpx

    base = f"http://127.0.0.1:{REGISTRY_PORT}/v2"
    accept = ", ".join(
        (
            "application/vnd.oci.image.index.v1+json",
            "application/vnd.oci.image.manifest.v1+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
            "application/vnd.docker.distribution.manifest.v2+json",
        )
    )
    try:
        with httpx.Client(timeout=10) as client:
            repos = client.get(f"{base}/_catalog").json().get("repositories") or []
            for repo in [r for r in repos if r.startswith(f"{IMAGE_PATH}/")]:
                tags = client.get(f"{base}/{repo}/tags/list").json().get("tags") or []
                for tag in tags:
                    head = client.head(f"{base}/{repo}/manifests/{tag}", headers={"Accept": accept})
                    digest = head.headers.get("Docker-Content-Digest")
                    if digest:
                        client.delete(f"{base}/{repo}/manifests/{digest}")
    except (httpx.HTTPError, ValueError):
        pass
    images = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    mine = [i for i in images if i.startswith(f"127.0.0.1:{REGISTRY_PORT}/{IMAGE_PATH}/")]
    if mine:
        subprocess.run(["docker", "rmi", "-f", *mine], capture_output=True, check=False)  # noqa: S603,S607


def cleanup(*, wait: bool = False) -> None:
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
    for kind in ("gateway", "certificate", "secret"):
        names = kubectl("-n", GATEWAY_NS, "get", kind, "-o", "name", check=False).stdout.split()
        for name in names:
            if name.split("/", 1)[1].startswith(LISTENER_PREFIX):
                kubectl("-n", GATEWAY_NS, "delete", name, "--ignore-not-found", check=False)
    for kind, name in (
        ("rolebinding", f"{PREFIX}orchestrator-listeners"),
        ("role", f"{PREFIX}orchestrator-listeners"),
        ("configmap", f"{PREFIX}team-orchestrator-listeners"),
    ):
        kubectl("-n", GATEWAY_NS, "delete", kind, name, "--ignore-not-found", check=False)
    for kind in ("validatingadmissionpolicybinding", "validatingadmissionpolicy"):
        for name in (
            "pods",
            "services",
            "orchestrator-scope",
            "orchestrator-listeners",
            "gateway-class",
        ):
            kubectl("delete", kind, f"{PREFIX}team-{name}", "--ignore-not-found", check=False)
    kubectl(
        "delete", "clusterrolebinding", f"{PREFIX}orchestrator", "--ignore-not-found", check=False
    )
    for name in ("team-deploy", "team-admin", "orchestrator"):
        kubectl("delete", "clusterrole", f"{PREFIX}{name}", "--ignore-not-found", check=False)
    _registry_cleanup()


@dataclass(frozen=True)
class Cluster:
    api: KubernetesApi
    """As the orchestrator's ServiceAccount (least privilege), not as cluster-admin."""
    namespace_settings: TeamNamespaceSettings
    apps_domain: str
    local_ca_file: Path
    """The local CA's certificate: it signs the team URLs and the teams server."""
    admin_url: str
    """The teams server's admin (not a superuser, like doadmin), through the tunnel."""
    db_ca_file: str
    db_host: str


def _teams_postgres() -> str:
    """The TLS-only teams Postgres stand-in (E07.S1's manifest). Returns the admin password."""
    password = secrets.token_hex(24)
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "teams-db-admin", "namespace": DB_NS},
        "stringData": {"password": password, "superuser": secrets.token_hex(24)},
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(secret))
    manifest = string.Template(TEAMS_POSTGRES.read_text()).substitute(
        NS=DB_NS, RUN_LABEL_KEY=RUN_LABEL_KEY, RUN_LABEL=RUN_LABEL, ISSUER=ISSUER
    )
    kubectl("apply", "-f", "-", stdin=manifest)
    kubectl(
        "-n", DB_NS, "wait", "certificate/teams-postgres", "--for=condition=Ready", "--timeout=90s"
    )
    kubectl(
        "-n",
        DB_NS,
        "rollout",
        "status",
        "statefulset/teams-postgres",
        "--timeout=180s",
        timeout=200,
    )
    return password


@pytest.fixture(scope="session")
def cluster(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Cluster]:
    guard()
    if gateway_value("{.metadata.labels.pathcreators\\.io/edge}") != "shared":
        pytest.fail(
            "The shared Gateway predates per-event Gateways (no pathcreators.io/edge label). "
            "Apply the platform-gateway chart: scripts/local-staging.sh apply"
        )
    apps = gateway_value('{.spec.listeners[?(@.name=="https-apps")].hostname}')
    assert apps.startswith("*."), apps
    cleanup(wait=True)  # a previous run (still terminating, or killed)
    forward: PodTunnel | None = None
    try:
        for ns in (DB_NS, SYSTEM_NS):
            kubectl("create", "namespace", ns)
            kubectl("label", "namespace", ns, f"{RUN_LABEL_KEY}={RUN_LABEL}")
        password = _teams_postgres()
        db_ca = tmp_path_factory.mktemp("teams-db") / "ca.crt"
        db_ca.write_bytes(
            base64.b64decode(
                kubectl(
                    "-n",
                    DB_NS,
                    "get",
                    "secret",
                    "teams-postgres-tls",
                    "-o",
                    "jsonpath={.data.ca\\.crt}",
                ).stdout
            )
        )
        forward = PodTunnel(str(KUBECONFIG), DB_NS, "teams-postgres-0", 5432)
        _wait_port(forward.port)

        settings = TeamNamespaceSettings(
            team_namespace_extra_labels={RUN_LABEL_KEY: RUN_LABEL},
            team_namespace_policy_prefix=f"{PREFIX}team-",
            team_namespace_policy_selector={
                "pathcreators.io/kind": "team",
                RUN_LABEL_KEY: RUN_LABEL,
            },
            team_namespace_teams_db_namespace=DB_NS,
            team_namespace_rbac_prefix=PREFIX,
            team_namespace_orchestrator_service_account=ORCHESTRATOR_SA,
            team_namespace_orchestrator_namespace=SYSTEM_NS,
            team_namespace_listener_namespace=GATEWAY_NS,
            team_namespace_gateway_class=GATEWAY,
            team_namespace_listener_prefix=LISTENER_PREFIX,
            team_namespace_apps_domain=apps[2:],
            team_namespace_listener_issuers=[ISSUER],
        )
        # What `helm upgrade --install … --set mode=cluster` installs, under test names.
        for obj in [*render_cluster_policies(settings), *render_cluster_rbac(settings)]:
            kubectl(
                "apply",
                "--server-side",
                "--field-manager=pc-e07s5-tests",
                "-f",
                "-",
                stdin=json.dumps(obj),
            )
        local_ca = tmp_path_factory.mktemp("local-ca") / "ca.crt"
        local_ca.write_bytes(
            base64.b64decode(
                kubectl(
                    "-n",
                    "cert-manager",
                    "get",
                    "secret",
                    ISSUER,
                    "-o",
                    "jsonpath={.data.ca\\.crt}",
                ).stdout
            )
        )
        kubectl("-n", SYSTEM_NS, "create", "serviceaccount", ORCHESTRATOR_SA)
        token = kubectl("-n", SYSTEM_NS, "create", "token", ORCHESTRATOR_SA, "--duration=1h").stdout
        server = kubectl(
            "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"
        ).stdout
        ca = kubectl(
            "config",
            "view",
            "--raw",
            "--minify",
            "-o",
            "jsonpath={.clusters[0].cluster.certificate-authority-data}",
        ).stdout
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
        yield Cluster(
            api=api,
            namespace_settings=settings,
            apps_domain=apps[2:],
            local_ca_file=local_ca,
            admin_url=(
                f"postgresql://teams_admin:{password}@127.0.0.1:{forward.port}/postgres"
                f"?sslmode=verify-full&sslrootcert={db_ca}"
            ),
            db_ca_file=str(db_ca),
            db_host=f"teams-postgres.{DB_NS}.svc.cluster.local",
        )
    finally:
        if forward is not None:
            forward.close()
        cleanup()
