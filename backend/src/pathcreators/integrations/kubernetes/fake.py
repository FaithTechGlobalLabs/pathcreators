"""An in-memory ``KubernetesApi`` for unit tests, with failure injection.

    fake = FakeKubernetesApi()
    fake.fail("apply", kind="Namespace", times=2, status=503)   # the next 2 applies fail
    fake.fail("apply", namespace="team-a-...", status=500)       # every apply there fails

Applying stores the object as given (labels, spec...), like server-side apply with one
manager. ``resource_version`` counts writes per object so tests can prove a re-run is a no-op
in effect (same content) while still being an apply. A created object gets a ``uid`` that later
applies keep, and a token is bound to its ServiceAccount's uid, as on a real cluster:
``token_valid`` is False once that account was deleted (even if re-created under its name).
"""

from __future__ import annotations

import copy
import itertools
import uuid
from dataclasses import dataclass, field
from typing import Any

from pathcreators.integrations.kubernetes.api import KubernetesError, Manifest, ObjectRef

Key = tuple[str, str, str | None, str]

CLUSTER_SCOPED = frozenset(
    {
        "Namespace",
        "ClusterRole",
        "ClusterRoleBinding",
        "ValidatingAdmissionPolicy",
        "ValidatingAdmissionPolicyBinding",
    }
)


@dataclass
class _Failure:
    op: str
    kind: str | None
    namespace: str | None
    times: int | None
    status: int
    reason: str


@dataclass
class FakeKubernetesApi:
    objects: dict[Key, Manifest] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    tokens: list[tuple[str, str, int]] = field(default_factory=list)
    _token_owners: dict[str, tuple[Key, str]] = field(default_factory=dict)
    """token -> (its ServiceAccount, that account's uid when it was minted)."""
    _failures: list[_Failure] = field(default_factory=list)
    _rv: itertools.count[int] = field(default_factory=lambda: itertools.count(1))

    # --- failure injection --------------------------------------------------------------

    def fail(
        self,
        op: str,
        *,
        kind: str | None = None,
        namespace: str | None = None,
        times: int | None = None,
        status: int = 503,
        reason: str = "ServiceUnavailable",
    ) -> None:
        self._failures.append(_Failure(op, kind, namespace, times, status, reason))

    def heal(self) -> None:
        self._failures.clear()

    def _maybe_fail(self, op: str, kind: str, namespace: str | None) -> None:
        for f in self._failures:
            if f.op != op or (f.kind and f.kind != kind):
                continue
            if f.namespace and f.namespace != namespace:
                continue
            if f.times is not None:
                if f.times <= 0:
                    continue
                f.times -= 1
            raise KubernetesError(f.status, f.reason, "injected failure")

    # --- KubernetesApi ------------------------------------------------------------------

    @staticmethod
    def _key(ref: ObjectRef) -> Key:
        ns = None if ref.kind in CLUSTER_SCOPED else ref.namespace
        return (ref.api_version, ref.kind, ns, ref.name)

    async def apply(self, manifest: Manifest) -> Manifest:
        ref = ObjectRef.of(manifest)
        self.calls.append(("apply", str(ref)))
        self._maybe_fail("apply", ref.kind, ref.namespace)
        if ref.namespace and ref.kind not in CLUSTER_SCOPED:
            ns = self._key(ObjectRef("v1", "Namespace", ref.namespace))
            if ns not in self.objects:
                raise KubernetesError(404, "NotFound", f'namespaces "{ref.namespace}" not found')
        stored = copy.deepcopy(manifest)
        meta = stored.setdefault("metadata", {})
        meta["resourceVersion"] = str(next(self._rv))
        existing = self.objects.get(self._key(ref))
        meta["uid"] = existing["metadata"]["uid"] if existing else str(uuid.uuid4())
        self.objects[self._key(ref)] = stored
        return copy.deepcopy(stored)

    async def create(self, manifest: Manifest) -> bool:
        ref = ObjectRef.of(manifest)
        self.calls.append(("create", str(ref)))
        self._maybe_fail("create", ref.kind, ref.namespace)
        if self._key(ref) in self.objects:
            return False
        await self.apply(manifest)
        self.calls.pop()
        return True

    async def get(self, ref: ObjectRef) -> Manifest | None:
        self.calls.append(("get", str(ref)))
        self._maybe_fail("get", ref.kind, ref.namespace)
        found = self.objects.get(self._key(ref))
        return copy.deepcopy(found) if found else None

    async def list_objects(
        self, api_version: str, kind: str, *, namespace: str | None = None, labels: str = ""
    ) -> list[Manifest]:
        self.calls.append(("list", f"{kind} {namespace or '*'} {labels}"))
        self._maybe_fail("list", kind, namespace)
        wanted = dict(p.split("=", 1) for p in labels.split(",") if p) if labels else {}
        out = []
        for (av, k, ns, _), obj in self.objects.items():
            if av != api_version or k != kind:
                continue
            if namespace is not None and ns != namespace:
                continue
            have = obj.get("metadata", {}).get("labels", {}) or {}
            if all(have.get(a) == b for a, b in wanted.items()):
                out.append(copy.deepcopy(obj))
        return out

    async def delete(self, ref: ObjectRef) -> bool:
        self.calls.append(("delete", str(ref)))
        self._maybe_fail("delete", ref.kind, ref.namespace)
        key = self._key(ref)
        if key not in self.objects:
            return False
        del self.objects[key]
        if ref.kind == "Namespace":
            for other in [k for k in self.objects if k[2] == ref.name]:
                del self.objects[other]
        return True

    async def create_token(
        self, namespace: str, service_account: str, *, seconds: int, audiences: list[str] | None
    ) -> str:
        self._maybe_fail("create_token", "TokenRequest", namespace)
        key = self._key(ObjectRef("v1", "ServiceAccount", service_account, namespace))
        account = self.objects.get(key)
        if not account:
            raise KubernetesError(404, "NotFound", "serviceaccount not found")
        self.tokens.append((namespace, service_account, seconds))
        token = f"fake-token-{namespace}-{service_account}-{len(self.tokens)}"
        self._token_owners[token] = (key, account["metadata"]["uid"])
        return token

    async def server(self) -> tuple[str, str | None]:
        return "https://kubernetes.fake:6443", None

    # --- test helpers -------------------------------------------------------------------

    def token_valid(self, token: str) -> bool:
        """Whether the API server would still accept ``token`` (its account, same uid, exists;
        expiry isn't modelled)."""
        owner = self._token_owners.get(token)
        if owner is None:
            return False
        key, uid = owner
        account = self.objects.get(key)
        return account is not None and account["metadata"]["uid"] == uid

    def kinds_in(self, namespace: str) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for _, kind, ns, name in self.objects:
            if ns == namespace:
                out.setdefault(kind, []).append(name)
        return {k: sorted(v) for k, v in sorted(out.items())}

    def find(self, kind: str, name: str, namespace: str | None = None) -> Any:
        for (_, k, ns, n), obj in self.objects.items():
            if k == kind and n == name and (namespace is None or ns == namespace):
                return obj
        return None
