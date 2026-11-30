"""The real Kubernetes client wrapper without a cluster: nothing blocks the event loop, an
unreachable cluster is remembered briefly, errors are mapped, and where the orchestrator may
run."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
import urllib3.exceptions

from pathcreators.integrations.kubernetes import KubernetesError, ObjectRef
from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi, discovery_cache_path
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.orchestrator.framework.lifespan import (
    OrchestratorPlacementError,
    check_api_placement,
)
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.settings import Environment, Settings


def kubeconfig(tmp_path: Path, server: str) -> str:
    path = tmp_path / "kubeconfig"
    path.write_text(
        "apiVersion: v1\nkind: Config\n"
        "clusters: [{name: c, cluster: "
        f"{{server: '{server}', insecure-skip-tls-verify: true}}}}]\n"
        "users: [{name: u, user: {token: t}}]\n"
        "contexts: [{name: x, context: {cluster: c, user: u}}]\ncurrent-context: x\n"
    )
    return str(path)


def test_constructing_does_no_io() -> None:
    api = DynamicKubernetesApi.from_settings(KubernetesSettings(kubernetes_kubeconfig="/nope"))
    assert api is not None  # a missing file only matters on first use, in a thread


async def test_unreachable_cluster_is_status_0_and_backs_off(tmp_path: Path) -> None:
    # 127.0.0.1:9 (discard) refuses connections at once.
    settings = KubernetesSettings(
        kubernetes_kubeconfig=kubeconfig(tmp_path, "https://127.0.0.1:9"),
        kubernetes_request_timeout_seconds=3,
    )
    api = DynamicKubernetesApi(settings)
    started = time.monotonic()
    loop_ticks = 0

    async def ticker() -> None:
        nonlocal loop_ticks
        while True:
            loop_ticks += 1
            await asyncio.sleep(0.01)

    tick = asyncio.create_task(ticker())
    with pytest.raises(KubernetesError) as err:
        await api.get(ObjectRef("v1", "Namespace", "x"))
    tick.cancel()
    assert err.value.status == 0
    assert err.value.retryable
    assert loop_ticks > 0 or time.monotonic() - started < 0.05  # the loop kept running
    # Remembered: the next call fails fast without another connection attempt.
    with pytest.raises(KubernetesError, match="next try"):
        await api.get(ObjectRef("v1", "Namespace", "x"))


async def test_wrong_cluster_is_refused(tmp_path: Path) -> None:
    settings = KubernetesSettings(
        kubernetes_kubeconfig=kubeconfig(tmp_path, "https://127.0.0.1:6443"),
        kubernetes_expected_server=":59020",
    )
    with pytest.raises(RuntimeError, match="refusing"):
        await DynamicKubernetesApi(settings).get(ObjectRef("v1", "Namespace", "x"))


def test_max_retry_error_counts_as_unreachable() -> None:
    from pathcreators.integrations.kubernetes.dynamic import UNREACHABLE

    assert issubclass(urllib3.exceptions.MaxRetryError, UNREACHABLE)


def test_discovery_cache_is_per_cluster() -> None:
    a = discovery_cache_path("https://a.example:6443")
    b = discovery_cache_path("https://b.example:6443")
    assert a != b
    assert a == discovery_cache_path("https://a.example:6443")


@pytest.mark.parametrize(
    ("environment", "enabled", "refused"),
    [
        (Environment.PRODUCTION, True, True),
        (Environment.STAGING, True, True),
        (Environment.PRODUCTION, False, False),
        (Environment.LOCAL, True, False),
        (Environment.TEST, True, False),
    ],
)
def test_the_api_process_never_runs_the_orchestrator_in_clusters(
    environment: Environment, enabled: bool, refused: bool
) -> None:
    settings = OrchestratorSettings(orchestrator_enabled=enabled)
    core = Settings.model_construct(environment=environment)
    if refused:
        with pytest.raises(OrchestratorPlacementError, match="only in the worker"):
            check_api_placement(settings, core)
    else:
        check_api_placement(settings, core)


async def test_the_fake_binds_tokens_to_their_service_account() -> None:
    """As on a real cluster (proven in tests/db/k8s_hardening): a token dies with the account it
    was minted for, even if an account of the same name is created again (F-03)."""
    from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi

    fake = FakeKubernetesApi()
    await fake.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "t"}})
    account = {
        "apiVersion": "v1",
        "kind": "ServiceAccount",
        "metadata": {"name": "deploy", "namespace": "t"},
    }
    await fake.apply(account)
    uid = fake.find("ServiceAccount", "deploy", "t")["metadata"]["uid"]
    token = await fake.create_token("t", "deploy", seconds=600, audiences=None)
    await fake.apply(account)  # an update keeps the account (and its uid)
    assert fake.find("ServiceAccount", "deploy", "t")["metadata"]["uid"] == uid
    assert fake.token_valid(token)
    await fake.delete(ObjectRef("v1", "ServiceAccount", "deploy", "t"))
    await fake.apply(account)
    assert fake.find("ServiceAccount", "deploy", "t")["metadata"]["uid"] != uid
    assert not fake.token_valid(token)
    assert fake.token_valid(await fake.create_token("t", "deploy", seconds=600, audiences=None))
    assert not fake.token_valid("made-up")
