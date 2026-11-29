"""E10.S2.T1 on the shared local staging cluster: recent app logs read as each team
namespace's own ``deploy`` ServiceAccount, with per-team scoping enforced by Kubernetes, and the
collector's redaction of the team's database password (see ``cluster.py``)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from kubernetes.client.exceptions import ApiException

from pathcreators.integrations.github import InMemoryGitHubClient
from pathcreators.integrations.kubernetes import KubernetesError
from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
from pathcreators.integrations.kubernetes.logs import DeployTokenLogReader
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.team_context.collector import Collector, TeamTarget
from pathcreators.team_context.snapshots import MemorySnapshotStore, TeamSnapshot
from tests.team_context.cluster import KUBECONFIG, TEAMS, Cluster, team_namespaces

pytestmark = [
    pytest.mark.k8s,
    pytest.mark.skipif(not KUBECONFIG, reason="PATHCREATORS_TEST_KUBECONFIG is not set"),
]


@pytest.fixture(scope="module")
def cluster(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Cluster]:
    with team_namespaces(tmp_path_factory.mktemp("e10s2-cluster")) as c:
        yield c


def orchestrator(cluster: Cluster) -> DynamicKubernetesApi:
    return DynamicKubernetesApi(
        KubernetesSettings(
            kubernetes_kubeconfig=str(cluster.orchestrator_kubeconfig),
            kubernetes_expected_server=":59020",
        )
    )


async def test_a_crashing_apps_logs_are_read_as_its_own_deploy_identity(cluster: Cluster) -> None:
    reader = DeployTokenLogReader(orchestrator(cluster))
    found = await reader.recent_logs(TEAMS["lumen"], tail_lines=50, limit_bytes=8192, max_pods=4)
    (pod,) = found.pods
    assert pod.restarts >= 1
    assert pod.reason in ("CrashLoopBackOff", "Error")
    text = "\n".join(c.text for c in found.logs)
    assert "SyntaxError" in text, text
    assert "/srv/app/main.py" in text
    # While it waits to restart, the kubelet serves the crashed run as the current one; the run
    # before is read too when the kubelet still keeps it (timing-dependent).
    assert any(c.previous for c in found.logs) or pod.reason == "CrashLoopBackOff"
    assert cluster.passwords["lumen"] in text, "raw: the reader itself doesn't redact"


async def test_kubernetes_keeps_each_read_inside_the_teams_namespace(cluster: Cluster) -> None:
    api = orchestrator(cluster)
    # The orchestrator's own identity can't read pods at all: reads go through `deploy`.
    with pytest.raises(KubernetesError) as refused:
        await api.list_objects("v1", "Pod", namespace=TEAMS["lumen"])
    assert refused.value.status == 403
    reader = DeployTokenLogReader(api)
    core = await reader._core(TEAMS["lumen"])
    try:
        with pytest.raises(ApiException) as cross:
            core.list_namespaced_pod(TEAMS["ember"])
        assert cross.value.status == 403
        with pytest.raises(ApiException) as secret:
            core.read_namespaced_secret("team-db", TEAMS["lumen"])
        assert secret.value.status == 403, "the deploy identity can't read Secrets"
        ember = await reader.recent_logs(TEAMS["ember"], tail_lines=5, limit_bytes=4096, max_pods=4)
        assert "ember is serving on 8080" in "\n".join(c.text for c in ember.logs)
    finally:
        reader.close()


async def test_the_collector_removes_the_teams_database_password(
    cluster: Cluster, tmp_path: Path
) -> None:
    api = orchestrator(cluster)
    collector = Collector(
        sessions=None,  # type: ignore[arg-type]  # only the log path runs here
        kubernetes=api,
        logs=DeployTokenLogReader(api),
        github=InMemoryGitHubClient(),
        store=MemorySnapshotStore(),
    )
    literals = await collector._team_literals(TEAMS["lumen"])
    assert literals is not None
    assert cluster.passwords["lumen"] in literals
    snap = TeamSnapshot(team_id=uuid.uuid4(), collected_at=datetime.now(UTC))
    await collector._read_logs(TeamTarget(snap.team_id, TEAMS["lumen"]), snap, literals)
    text = "\n".join(b.text for b in snap.logs)
    assert "SyntaxError" in text
    assert cluster.passwords["lumen"] not in text
    assert "[removed]" in text
    assert snap.pods[0].reason in ("CrashLoopBackOff", "Error")
