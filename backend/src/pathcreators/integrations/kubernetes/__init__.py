"""Kubernetes client for the orchestrator (zone int-k8s).

* ``KubernetesApi``: the interface (``api.py``); ``DynamicKubernetesApi`` is the real one,
  ``FakeKubernetesApi`` the in-memory one for tests.
* ``team_namespace``: the objects of a team namespace and the cluster-wide team policies
  (ADR-005), kept equal to the Helm chart ``infra/helm/team-namespace`` by a test.
"""

from __future__ import annotations

from functools import cache

from pathcreators.integrations.kubernetes.api import (
    MANAGED_BY,
    MANAGED_BY_LABEL,
    KubernetesApi,
    KubernetesError,
    Manifest,
    ObjectRef,
)
from pathcreators.integrations.kubernetes.settings import KubernetesSettings


@cache
def get_kubernetes_api() -> KubernetesApi:
    """The process-wide client, from ``KubernetesSettings`` (built on first use)."""
    from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
    from pathcreators.settings import get_settings

    return DynamicKubernetesApi.from_settings(get_settings(KubernetesSettings))


__all__ = [
    "MANAGED_BY",
    "MANAGED_BY_LABEL",
    "KubernetesApi",
    "KubernetesError",
    "KubernetesSettings",
    "Manifest",
    "ObjectRef",
    "get_kubernetes_api",
]
