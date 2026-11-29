"""The namespace and database reconcilers against the fake Kubernetes API (no cluster)."""

from __future__ import annotations

import base64
import copy
import dataclasses
import uuid
from pathlib import Path
from typing import Any

import pytest

from pathcreators.integrations.kubernetes import ObjectRef
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.team_namespace import (
    TeamNamespaceSettings,
    render_cluster_policies,
)
from pathcreators.integrations.teams_database import TeamsDatabaseSettings
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileContext, ReconcileError
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler

TEAM = uuid.uuid4()
SPEC = EnvironmentSpec(
    environment_id=uuid.uuid4(),
    team_id=TEAM,
    event_id=uuid.uuid4(),
    team_name="Lumen",
    event_name="BN1",
    namespace=f"team-bn1-lumen-{TEAM.hex}",
    database_name=f"t_bn1_lumen_{TEAM.hex}",
)
CTX = ReconcileContext(spec=SPEC, attempt=1)


async def with_policies(fake: FakeKubernetesApi, s: TeamNamespaceSettings) -> None:
    for obj in render_cluster_policies(s):
        await fake.apply(obj)


# --- namespace ----------------------------------------------------------------------------


async def test_refuses_without_cluster_policies() -> None:
    fake = FakeKubernetesApi()
    reconciler = NamespaceReconciler(fake, TeamNamespaceSettings())
    with pytest.raises(
        ReconcileError, match="pathcreators-team-orchestrator-scope is missing"
    ) as err:
        await reconciler.reconcile(CTX)
    assert err.value.retryable is False
    assert fake.kinds_in(SPEC.namespace) == {}


@pytest.mark.parametrize("break_it", ["warn-only", "wrong-namespaces"])
async def test_refuses_policies_that_do_not_bite(break_it: str) -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    if break_it == "warn-only":
        binding = fake.find("ValidatingAdmissionPolicyBinding", "pathcreators-team-services")
        binding["spec"]["validationActions"] = ["Warn"]
        message = "does not deny"
    else:
        policy = fake.find("ValidatingAdmissionPolicy", "pathcreators-team-pods")
        policy["spec"]["matchConstraints"]["namespaceSelector"] = {"matchLabels": {"x": "y"}}
        message = "covers the wrong namespaces"
    with pytest.raises(ReconcileError, match=message) as err:
        await NamespaceReconciler(fake, s).reconcile(CTX)
    assert not err.value.retryable


async def test_admin_binding_is_created_not_applied() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    await NamespaceReconciler(fake, s).reconcile(CTX)
    ns_calls = [c for c in fake.calls if SPEC.namespace in c[1] and c[0] != "get"]
    assert ns_calls[0] == ("apply", f"Namespace {SPEC.namespace}")
    assert ns_calls[1] == ("create", f"RoleBinding {SPEC.namespace}/pathcreators-orchestrator")


async def test_namespace_teardown_is_idempotent() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    reconciler = NamespaceReconciler(fake, s)
    await reconciler.reconcile(CTX)
    await reconciler.teardown(CTX)
    assert fake.find("Namespace", SPEC.namespace) is None
    assert fake.kinds_in(SPEC.namespace) == {}
    await reconciler.teardown(CTX)  # already gone: fine
    fake.fail("delete", kind="Namespace", status=503)
    with pytest.raises(ReconcileError, match="delete the namespace") as err:
        await reconciler.teardown(CTX)
    assert err.value.retryable


async def test_installs_policies_when_allowed() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings(team_namespace_manage_cluster_policies=True)
    await NamespaceReconciler(fake, s).reconcile(CTX)
    assert fake.find("ValidatingAdmissionPolicy", "pathcreators-team-services") is not None


async def test_creates_every_object_and_is_idempotent() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    reconciler = NamespaceReconciler(fake, s)
    result = await reconciler.reconcile(CTX)
    assert result.details["namespace"] == SPEC.namespace
    expected = {
        "LimitRange": ["team"],
        "NetworkPolicy": sorted(
            [
                "default-deny",
                "allow-from-gateway",
                "allow-same-namespace",
                "allow-dns",
                "allow-teams-db",
                "allow-internet-https",
            ]
        ),
        "ResourceQuota": ["team"],
        "RoleBinding": ["deploy", "pathcreators-orchestrator"],
        "ServiceAccount": ["default", "deploy"],
    }
    assert fake.kinds_in(SPEC.namespace) == expected
    before = copy.deepcopy(fake.objects)
    await reconciler.reconcile(CTX)
    assert fake.kinds_in(SPEC.namespace) == expected  # no duplicates
    for key, obj in fake.objects.items():
        a = {k: v for k, v in obj.items() if k != "metadata"}
        b = {k: v for k, v in before[key].items() if k != "metadata"}
        assert a == b


async def test_prunes_objects_the_template_no_longer_has() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    reconciler = NamespaceReconciler(fake, s)
    await reconciler.reconcile(CTX)
    stale: dict[str, Any] = {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": "allow-old-thing",
            "namespace": SPEC.namespace,
            "labels": {"app.kubernetes.io/managed-by": "pathcreators-orchestrator"},
        },
        "spec": {"podSelector": {}},
    }
    teams_own: dict[str, Any] = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "app-config", "namespace": SPEC.namespace},
    }
    await fake.apply(stale)
    await fake.apply(teams_own)
    result = await reconciler.reconcile(CTX)
    assert result.details["pruned"] == ["NetworkPolicy/allow-old-thing"]
    assert fake.find("NetworkPolicy", "allow-old-thing") is None
    assert fake.find("ConfigMap", "app-config") is not None  # never the team's own objects


async def test_terminating_namespace_is_retried() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    await fake.apply(
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": SPEC.namespace},
            "status": {"phase": "Terminating"},
        }
    )
    with pytest.raises(ReconcileError, match="still being deleted") as err:
        await NamespaceReconciler(fake, s).reconcile(CTX)
    assert err.value.retryable


@pytest.mark.parametrize(("status", "retryable"), [(503, True), (500, True), (403, False)])
async def test_cluster_errors_are_reported_plainly(status: int, retryable: bool) -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings()
    await with_policies(fake, s)
    fake.fail("apply", kind="NetworkPolicy", status=status, reason="Nope")
    with pytest.raises(ReconcileError, match="The cluster refused to create NetworkPolicy") as err:
        await NamespaceReconciler(fake, s).reconcile(CTX)
    assert err.value.retryable is retryable


async def test_cluster_unreachable_is_retryable() -> None:
    fake = FakeKubernetesApi()
    s = TeamNamespaceSettings(team_namespace_manage_cluster_policies=True)
    fake.fail("apply", status=0, reason="ConnectionError")
    with pytest.raises(ReconcileError, match="Could not reach the cluster") as err:
        await NamespaceReconciler(fake, s).reconcile(CTX)
    assert err.value.retryable


# --- database -----------------------------------------------------------------------------


class FakeAdmin:
    def __init__(self, fail: BaseException | None = None) -> None:
        self.provisioned: list[tuple[str, str, str]] = []
        self.stopped: list[bool] = []
        self.dropped: list[str] = []
        self.prepared = 0
        self.fail = fail

    async def prepare_server(self, databases: list[str]) -> list[str]:
        self.prepared += 1
        return []

    async def provision(
        self, *, database: str, role: str, password: str, stopped: bool = False
    ) -> None:
        if self.fail:
            raise self.fail
        self.provisioned.append((database, role, password))
        self.stopped.append(stopped)

    async def drop(self, *, database: str, role: str) -> None:
        if self.fail:
            raise self.fail
        self.dropped.append(database)


@pytest.fixture
def ca_file(tmp_path: Path) -> str:
    path = tmp_path / "ca.crt"
    path.write_text("-----BEGIN CERTIFICATE-----\nlocal\n-----END CERTIFICATE-----\n")
    return str(path)


async def namespace_ready(fake: FakeKubernetesApi) -> None:
    await fake.apply(
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": SPEC.namespace}}
    )


def secret_data(fake: FakeKubernetesApi) -> dict[str, str]:
    secret = fake.find("Secret", "team-db", SPEC.namespace)
    return {k: base64.b64decode(v).decode() for k, v in secret["data"].items()}


async def test_database_writes_secret_and_keeps_password(ca_file: str) -> None:
    fake = FakeKubernetesApi()
    await namespace_ready(fake)
    admin = FakeAdmin()
    s = TeamsDatabaseSettings(teams_database_ca_file=ca_file, teams_database_host="db.internal")
    reconciler = DatabaseReconciler(fake, admin, s)  # type: ignore[arg-type]
    result = await reconciler.reconcile(CTX)
    assert result.db_secret_ref == f"{SPEC.namespace}/team-db"
    assert "password" not in str(result.details).lower()
    first = secret_data(fake)
    assert first["PGUSER"] == SPEC.database_name
    assert first["PGHOST"] == "db.internal"
    assert first["ca.crt"].startswith("-----BEGIN CERTIFICATE-----")
    await reconciler.reconcile(CTX)
    second = secret_data(fake)
    # Re-running converges with the same password: the team's app keeps working.
    assert second["PGPASSWORD"] == first["PGPASSWORD"]
    assert len({p for _, _, p in admin.provisioned}) == 1
    assert admin.prepared == 1


async def test_database_needs_ca_and_admin_url(ca_file: str) -> None:
    fake = FakeKubernetesApi()
    await namespace_ready(fake)
    no_ca = DatabaseReconciler(fake, FakeAdmin(), TeamsDatabaseSettings())  # type: ignore[arg-type]
    with pytest.raises(ReconcileError, match="CA certificate") as err:
        await no_ca.reconcile(CTX)
    assert not err.value.retryable
    no_admin = DatabaseReconciler(fake, None, TeamsDatabaseSettings(teams_database_ca_file=ca_file))
    with pytest.raises(ReconcileError, match="teams_database_admin_url") as err:
        await no_admin.reconcile(CTX)
    assert not err.value.retryable


async def test_database_server_down_is_retryable(ca_file: str) -> None:
    fake = FakeKubernetesApi()
    await namespace_ready(fake)
    s = TeamsDatabaseSettings(teams_database_ca_file=ca_file)
    reconciler = DatabaseReconciler(fake, FakeAdmin(fail=ConnectionRefusedError()), s)  # type: ignore[arg-type]
    with pytest.raises(ReconcileError, match="Could not reach the teams database") as err:
        await reconciler.reconcile(CTX)
    assert err.value.retryable
    assert fake.find("Secret", "team-db", SPEC.namespace) is None


async def test_database_secret_write_failure(ca_file: str) -> None:
    fake = FakeKubernetesApi()
    await namespace_ready(fake)
    fake.fail("apply", kind="Secret", status=503)
    s = TeamsDatabaseSettings(teams_database_ca_file=ca_file)
    with pytest.raises(ReconcileError, match="database Secret"):
        await DatabaseReconciler(fake, FakeAdmin(), s).reconcile(CTX)  # type: ignore[arg-type]


def test_object_ref_str() -> None:
    assert str(ObjectRef("v1", "Secret", "team-db", "ns")) == "Secret ns/team-db"


async def test_database_keeps_a_size_stop(ca_file: str) -> None:
    fake = FakeKubernetesApi()
    await namespace_ready(fake)
    admin = FakeAdmin()
    settings = TeamsDatabaseSettings(teams_database_ca_file=ca_file)
    reconciler = DatabaseReconciler(fake, admin, settings)  # type: ignore[arg-type]
    stopped = ReconcileContext(
        spec=dataclasses.replace(SPEC, database_size_state="stopped"), attempt=1
    )
    await reconciler.reconcile(stopped)
    await reconciler.reconcile(CTX)
    assert admin.stopped == [True, False]


async def test_database_teardown(ca_file: str) -> None:
    admin = FakeAdmin()
    reconciler = DatabaseReconciler(FakeKubernetesApi(), admin, TeamsDatabaseSettings())  # type: ignore[arg-type]
    await reconciler.teardown(CTX)
    assert admin.dropped == [SPEC.database_name]
    broken = FakeAdmin(fail=OSError())
    down = DatabaseReconciler(FakeKubernetesApi(), broken, TeamsDatabaseSettings())  # type: ignore[arg-type]
    with pytest.raises(ReconcileError, match="remove the team's database") as err:
        await down.teardown(CTX)
    assert err.value.retryable
