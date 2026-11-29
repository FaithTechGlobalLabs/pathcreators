"""Integration fixtures on the shared local staging cluster (k3d ``pc-e01s2``).

Runs only with ``PATHCREATORS_TEST_KUBECONFIG`` pointing at that cluster's kubeconfig::

    k3d kubeconfig get pc-e01s2 > .run/pc-e01s2.kubeconfig
    PATHCREATORS_TEST_KUBECONFIG=$PWD/.run/pc-e01s2.kubeconfig just backend::test tests/db/k8s

Everything this creates is scoped to the run and removed afterwards, even on failure:

* namespaces ``pc-e07s1-…`` only (team namespaces, the teams-Postgres stand-in, a "not a
  team" namespace), all labelled ``pathcreators.io/test-run=pc-e07s1``;
* the three admission policies and the orchestrator's three ClusterRoles and ClusterRoleBinding
  under test names (``pc-e07s1-…``), and its listeners Role and RoleBinding in the shared
  Gateway's namespace (E07.S4); the team policies' namespace selector also requires that
  label and the scope policy matches only the test's ServiceAccount, so nothing else on the
  shared cluster is affected;
* the orchestrator runs as ServiceAccount ``pc-e07s1-system/pc-e07s1-orchestrator`` with a
  short-lived token, never as cluster-admin (the probes and checks use the admin kubeconfig);
* team databases and roles ``pc_e07s1_…`` on the stand-in (which is deleted with its
  namespace);
* a port-forward tunnel on a free 127.0.0.1 port chosen at runtime.

The scripts refuse a kubeconfig whose server isn't the shared cluster's API port (59020).
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import secrets
import shutil
import socket
import socketserver
import string
import subprocess
import threading
import time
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

KUBECONFIG = os.environ.get("PATHCREATORS_TEST_KUBECONFIG")
API_PORT = os.environ.get("PC_STAGING_API_PORT", "59020")
PREFIX = "pc-e07s1-"
RUN_LABEL_KEY = "pathcreators.io/test-run"
RUN_LABEL = "pc-e07s1"
DB_NS = f"{PREFIX}teamsdb"
OUTSIDE_NS = f"{PREFIX}outside"
SYSTEM_NS = f"{PREFIX}system"
ORCHESTRATOR_SA = f"{PREFIX}orchestrator"
HERE = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/tests/db/k8s/" in str(item.path):
            item.add_marker(pytest.mark.k8s)
            if not KUBECONFIG:
                item.add_marker(pytest.mark.skip(reason="PATHCREATORS_TEST_KUBECONFIG is not set"))


def kubectl(
    *args: str, stdin: str | None = None, check: bool = True, timeout: float = 120
) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("kubectl")
    assert exe, "kubectl is required for the k8s tests"
    env = {**os.environ, "KUBECONFIG": str(KUBECONFIG)}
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


class PodTunnel:
    """127.0.0.1:``local`` -> ``pod``:``port``, one Kubernetes port-forward stream per TCP
    connection. (``kubectl port-forward`` exits as soon as one forwarded connection is
    reset, which Postgres does on every TLS disconnect, taking all other connections with
    it.) ``local`` defaults to a free port the kernel picks; ``.port`` is the one bound."""

    def __init__(
        self, kubeconfig: str, namespace: str, pod: str, port: int, local: int = 0
    ) -> None:
        from kubernetes import client, config
        from kubernetes.stream import portforward

        core = client.CoreV1Api(config.new_client_from_config(config_file=kubeconfig))  # type: ignore[no-untyped-call]

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                pf = portforward(
                    core.connect_get_namespaced_pod_portforward, pod, namespace, ports=str(port)
                )
                up = pf.socket(port)
                up.setblocking(True)
                pumper = threading.Thread(target=_pump, args=(up, self.request), daemon=True)
                pumper.start()
                _pump(self.request, up)
                pumper.join(5)
                up.close()
                pf.close()

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = Server(("127.0.0.1", local), Handler)
        self.port: int = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def _pump(src: Any, dst: Any) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (src, dst):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


@dataclass(frozen=True)
class Cluster:
    api: KubernetesApi
    """As the orchestrator's ServiceAccount (least privilege), not as cluster-admin."""
    orchestrator_kubeconfig: str
    namespace_settings: TeamNamespaceSettings
    admin_url: str
    ca_file: str
    db_host: str
    api_service_ip: str
    node_ips: dict[str, str]


def _wait_port(port: int, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.3)
    raise AssertionError(f"port-forward on {port} never opened")


def cleanup(*, wait: bool = True) -> None:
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
    for kind in ("validatingadmissionpolicybinding", "validatingadmissionpolicy"):
        for name in ("pods", "services", "orchestrator-scope"):
            kubectl("delete", kind, f"{PREFIX}team-{name}", "--ignore-not-found", check=False)
    kubectl(
        "delete", "clusterrolebinding", f"{PREFIX}orchestrator", "--ignore-not-found", check=False
    )
    for name in ("team-deploy", "team-admin", "orchestrator"):
        kubectl("delete", "clusterrole", f"{PREFIX}{name}", "--ignore-not-found", check=False)
    # The listeners Role in the shared Gateway's namespace (render_cluster_rbac, E07.S4).
    for kind in ("rolebinding", "role"):
        kubectl(
            "-n",
            TeamNamespaceSettings().team_namespace_listener_namespace,
            "delete",
            kind,
            f"{PREFIX}orchestrator-listeners",
            "--ignore-not-found",
            check=False,
        )


@pytest.fixture(scope="session")
def cluster(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Cluster]:
    guard()
    cleanup()  # a previous run that was killed
    for ns in (DB_NS, OUTSIDE_NS, SYSTEM_NS):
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
        issuer = kubectl(
            "get", "clusterissuer", "pathcreators-local-ca", "-o", "name"
        ).stdout.strip()
        assert issuer, "the local CA ClusterIssuer is missing"
        manifest = string.Template((HERE / "teams_postgres.yaml").read_text()).substitute(
            NS=DB_NS,
            RUN_LABEL_KEY=RUN_LABEL_KEY,
            RUN_LABEL=RUN_LABEL,
            ISSUER="pathcreators-local-ca",
        )
        kubectl("apply", "-f", "-", stdin=manifest)
        kubectl(
            "-n",
            DB_NS,
            "wait",
            "certificate/teams-postgres",
            "--for=condition=Ready",
            "--timeout=90s",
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
        ca_b64 = kubectl(
            "-n", DB_NS, "get", "secret", "teams-postgres-tls", "-o", "jsonpath={.data.ca\\.crt}"
        ).stdout
        ca_file = tmp_path_factory.mktemp("teams-db") / "ca.crt"
        ca_file.write_bytes(base64.b64decode(ca_b64))

        forward = PodTunnel(str(KUBECONFIG), DB_NS, "teams-postgres-0", 5432)
        _wait_port(forward.port)

        ns_settings = TeamNamespaceSettings(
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
        )
        # What `helm upgrade --install … --set mode=cluster` installs, under test names.
        for obj in [*render_cluster_policies(ns_settings), *render_cluster_rbac(ns_settings)]:
            kubectl(
                "apply",
                "--server-side",
                "--field-manager=pc-e07s1-tests",
                "-f",
                "-",
                stdin=json.dumps(obj),
            )
        # The orchestrator runs as its own ServiceAccount, never as cluster-admin.
        kubectl("-n", SYSTEM_NS, "create", "serviceaccount", ORCHESTRATOR_SA)
        token = kubectl("-n", SYSTEM_NS, "create", "token", ORCHESTRATOR_SA, "--duration=2h").stdout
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
        node_ips = {
            line.split()[0]: line.split()[1]
            for line in kubectl(
                "get",
                "nodes",
                "-o",
                "jsonpath={range .items[*]}{.metadata.name} "
                '{.status.addresses[0].address}{"\\n"}{end}',
            ).stdout.splitlines()
            if line.strip()
        }
        yield Cluster(
            api=api,
            orchestrator_kubeconfig=str(sa_kubeconfig),
            namespace_settings=ns_settings,
            admin_url=(
                f"postgresql://teams_admin:{password}@127.0.0.1:{forward.port}/postgres"
                f"?sslmode=verify-full&sslrootcert={ca_file}"
            ),
            ca_file=str(ca_file),
            db_host=f"teams-postgres.{DB_NS}.svc.cluster.local",
            api_service_ip=kubectl(
                "get", "svc", "kubernetes", "-n", "default", "-o", "jsonpath={.spec.clusterIP}"
            ).stdout,
            node_ips=node_ips,
        )
    finally:
        if forward is not None:
            forward.close()
        cleanup(wait=False)
