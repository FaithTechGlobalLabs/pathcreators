"""How PathCreators reaches the cluster (env ``PATHCREATORS_KUBERNETES_*``).

In a cluster the orchestrator uses its pod's ServiceAccount (in-cluster config); locally and
in integration tests it uses a kubeconfig file. The kubeconfig is a path, not a secret value:
the file itself lives in ``.run/`` (git-ignored), never in the repo.
"""

from __future__ import annotations

from pathcreators.settings import ModuleSettings


class KubernetesSettings(ModuleSettings):
    kubernetes_kubeconfig: str | None = None
    """Path to a kubeconfig. Unset: in-cluster config (the pod's ServiceAccount)."""
    kubernetes_context: str | None = None
    kubernetes_expected_server: str | None = None
    """If set, refuse to act unless the API server URL ends with this (for example
    ``:59020``), so a test can never touch a cluster it didn't mean to."""
    kubernetes_request_timeout_seconds: float = 30.0
    kubernetes_field_manager: str = "pathcreators-orchestrator"
