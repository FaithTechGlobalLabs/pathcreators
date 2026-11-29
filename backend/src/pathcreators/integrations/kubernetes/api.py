"""The small Kubernetes surface PathCreators needs, as an interface.

The orchestrator and its reconcilers only ever use ``KubernetesApi``. ``DynamicKubernetesApi``
(``dynamic.py``) implements it with the official client; ``FakeKubernetesApi`` (``fake.py``)
implements it in memory for unit tests, with failure injection.

Objects are plain dicts (``apiVersion``, ``kind``, ``metadata``...), as in YAML. Writes are
**server-side apply** with one field manager, so applying the same objects twice changes
nothing, and a field someone else set by hand is taken back (``force``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

Manifest = dict[str, Any]

MANAGED_BY_LABEL = "app.kubernetes.io/managed-by"
MANAGED_BY = "pathcreators-orchestrator"


class KubernetesError(Exception):
    """A Kubernetes API call failed. ``status`` is the HTTP status (0: no answer)."""

    def __init__(self, status: int, reason: str, message: str = "") -> None:
        super().__init__(f"{status} {reason}: {message}" if message else f"{status} {reason}")
        self.status = status
        self.reason = reason
        self.message = message

    @property
    def not_found(self) -> bool:
        return self.status == 404

    @property
    def retryable(self) -> bool:
        """Worth trying again: no answer, conflicts, throttling, server errors."""
        return self.status in (0, 409, 429) or self.status >= 500


@dataclass(frozen=True)
class ObjectRef:
    api_version: str
    kind: str
    name: str
    namespace: str | None = None

    @classmethod
    def of(cls, manifest: Manifest) -> ObjectRef:
        meta = manifest.get("metadata", {})
        return cls(manifest["apiVersion"], manifest["kind"], meta["name"], meta.get("namespace"))

    def __str__(self) -> str:
        where = f"{self.namespace}/" if self.namespace else ""
        return f"{self.kind} {where}{self.name}"


class KubernetesApi(Protocol):
    async def apply(self, manifest: Manifest) -> Manifest:
        """Server-side apply one object; returns it as the API now has it."""

    async def create(self, manifest: Manifest) -> bool:
        """Create (POST) if missing; ``False`` if it already existed. For the one object the
        orchestrator may create but not yet patch: the RoleBinding that grants it the right
        to patch everything else in a new team namespace."""

    async def get(self, ref: ObjectRef) -> Manifest | None:
        """The object, or ``None`` if it doesn't exist."""

    async def list_objects(
        self, api_version: str, kind: str, *, namespace: str | None = None, labels: str = ""
    ) -> list[Manifest]:
        """Objects of a kind (in one namespace, or cluster-wide), filtered by label selector."""

    async def delete(self, ref: ObjectRef) -> bool:
        """Delete; ``False`` if it was already gone."""

    async def create_token(
        self, namespace: str, service_account: str, *, seconds: int, audiences: list[str] | None
    ) -> str:
        """A bound, expiring ServiceAccount token (TokenRequest)."""

    async def server(self) -> tuple[str, str | None]:
        """The API server URL and its CA bundle (base64 PEM), for kubeconfigs we hand out."""
