"""E13.S2 on the shared local staging cluster (k3d ``pc-e01s2``): the close policy's app
removal deletes a team's route and namespace (workloads, services, volumes claims, secrets),
so nothing billable stays.

Runs only with ``PATHCREATORS_TEST_KUBECONFIG`` (see ``conftest.py``). It needs none of the
E07.S1 fixtures: it works in its own namespace ``pc-e13s2-…`` (labelled
``pathcreators.io/test-run=pc-e13s2``) with the admin kubeconfig, and removes it even on
failure.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.orchestrator.framework.close import CloseContext, CloseSnapshot
from pathcreators.orchestrator.framework.reconciler import EnvironmentSpec, ReconcileContext
from pathcreators.orchestrator.reconcilers.close_policy import AppRemove
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.web_address import WebAddressReconciler
from pathcreators.orchestrator.state.machine import PartState
from tests.db.k8s.conftest import API_PORT, KUBECONFIG, guard, kubectl


class _Book:
    def __init__(self) -> None:
        self.released: list[uuid.UUID] = []

    async def release(self, environment_id: uuid.UUID) -> None:
        self.released.append(environment_id)


def team_objects(ns: str) -> str:
    return f"""
apiVersion: v1
kind: Namespace
metadata:
  name: {ns}
  labels: {{pathcreators.io/test-run: pc-e13s2}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: web, namespace: {ns}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: web}}}}
  template:
    metadata: {{labels: {{app: web}}}}
    spec:
      containers:
        - {{name: web, image: registry.k8s.io/pause:3.9}}
---
apiVersion: v1
kind: Service
metadata: {{name: web, namespace: {ns}}}
spec:
  selector: {{app: web}}
  ports: [{{port: 80}}]
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {{name: data, namespace: {ns}}}
spec:
  accessModes: [ReadWriteOnce]
  resources: {{requests: {{storage: 16Mi}}}}
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: {{name: web, namespace: {ns}}}
spec:
  hostnames: [lumen.e13s2.apps.pathcreators.localtest.me]
  rules: [{{backendRefs: [{{name: web, port: 80}}]}}]
"""


@pytest.fixture
def namespace() -> Iterator[str]:
    guard()
    ns = f"pc-e13s2-{uuid.uuid4().hex[:8]}"
    kubectl("apply", "-f", "-", stdin=team_objects(ns))
    try:
        yield ns
    finally:
        kubectl("delete", "namespace", ns, "--ignore-not-found", "--wait=false", check=False)


async def test_app_removal_leaves_nothing_in_the_cluster(namespace: str) -> None:
    api = DynamicKubernetesApi(
        KubernetesSettings(
            kubernetes_kubeconfig=KUBECONFIG, kubernetes_expected_server=f":{API_PORT}"
        )
    )
    team_id = uuid.uuid4()
    spec = EnvironmentSpec(
        environment_id=uuid.uuid4(),
        team_id=team_id,
        event_id=uuid.uuid4(),
        team_name="Lumen",
        event_name="E13S2",
        namespace=namespace,
        database_name=f"pc_e13s2_{team_id.hex}",
    )
    reconcilers: dict[str, WebAddressReconciler | NamespaceReconciler] = {
        "web_address": WebAddressReconciler(api=api, book=_Book()),  # type: ignore[arg-type]
        "namespace": NamespaceReconciler(api=api),
    }
    present = {"web_address", "namespace", "database"}

    async def teardown(part: str) -> bool:
        if part not in present or part not in reconcilers:
            return False
        await reconcilers[part].teardown(ReconcileContext(spec=spec, attempt=1))
        present.discard(part)
        return True

    now = datetime.now(UTC)
    ctx = CloseContext(
        close=CloseSnapshot(uuid.uuid4(), team_id, spec.event_id, spec.environment_id, now),
        step="app_remove",
        attempt=1,
        now=now,
        database=None,  # type: ignore[arg-type]
        spec=spec,
        parts=dict.fromkeys(present, PartState.SUCCEEDED),
        teardown=teardown,
    )
    outcome = await AppRemove().run(ctx)
    assert outcome.state == "succeeded"
    assert outcome.details["removed"] == ["web_address", "namespace"]
    assert outcome.requeue == ("database_dump",)  # a last copy once the app is gone

    deadline = time.time() + 120
    while time.time() < deadline:
        found = kubectl("get", "namespace", namespace, "--ignore-not-found", "-o", "name").stdout
        if not found.strip():
            break
        await asyncio.sleep(2)
    else:
        raise AssertionError(f"namespace {namespace} still there after 2 minutes")
    left = kubectl(
        "get",
        "deploy,svc,pvc,httproute",
        "-n",
        namespace,
        "--ignore-not-found",
        "-o",
        "name",
        check=False,
    ).stdout
    assert left.strip() == ""
    # Running it again is fine: already gone.
    present.update({"web_address", "namespace"})
    again = await AppRemove().run(ctx)
    assert again.state == "succeeded"
