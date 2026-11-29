"""``KubernetesApi`` on the official Python client (implementation-plan §3.2).

The client is synchronous, so nothing here touches the network or the disk on the event
loop: building the client (reading the kubeconfig, API discovery) and every call run in a
worker thread, under a timeout. If the cluster can't be reached, the failure is remembered
for a short, growing interval (2 s up to 60 s) so a burst of jobs doesn't pile up threads on
a dead endpoint. Discovery is cached on disk per cluster (the cache file is keyed by the API
server's address). Errors become ``KubernetesError`` with the HTTP status and the API's
reason, never the request body (which may hold a Secret); no answer at all is status 0.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, TypeVar

import urllib3.exceptions
from kubernetes import client, config, dynamic
from kubernetes.client.exceptions import ApiException
from kubernetes.dynamic.exceptions import DynamicApiError, ResourceNotFoundError

from pathcreators.integrations.kubernetes.api import KubernetesError, Manifest, ObjectRef
from pathcreators.integrations.kubernetes.settings import KubernetesSettings

T = TypeVar("T")

UNREACHABLE = (urllib3.exceptions.HTTPError, OSError, ConnectionError)


def _error(exc: Exception) -> KubernetesError:
    if isinstance(exc, ResourceNotFoundError):
        return KubernetesError(404, "ResourceNotFound", str(exc)[:200])
    status = int(getattr(exc, "status", 0) or 0)
    reason = str(getattr(exc, "reason", type(exc).__name__))
    message = ""
    body = getattr(exc, "body", None)
    if body:
        try:
            message = str(json.loads(body).get("message", ""))[:500]
        except (ValueError, AttributeError):
            message = ""
    return KubernetesError(status, reason, message)


def discovery_cache_path(host: str) -> Path:
    digest = hashlib.sha256(host.encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"pathcreators-k8s-discovery-{os.getuid()}-{digest}.json"


@dataclass
class _Clients:
    api: Any
    dynamic: Any
    core: Any


class DynamicKubernetesApi:
    def __init__(
        self, settings: KubernetesSettings, *, connect_timeout: float | None = None
    ) -> None:
        self._settings = settings
        self._timeout = settings.kubernetes_request_timeout_seconds
        self._connect_timeout = connect_timeout or settings.kubernetes_request_timeout_seconds
        self._clients: _Clients | None = None
        self._lock = asyncio.Lock()
        self._failed_until = 0.0
        self._fail_backoff = 2.0

    @classmethod
    def from_settings(cls, settings: KubernetesSettings) -> DynamicKubernetesApi:
        """No I/O: the client is built on first use, in a thread."""
        return cls(settings)

    def _build(self) -> _Clients:
        s = self._settings
        if s.kubernetes_kubeconfig:
            api_client = config.new_client_from_config(  # type: ignore[no-untyped-call]
                config_file=s.kubernetes_kubeconfig, context=s.kubernetes_context
            )
        else:
            configuration = client.Configuration()
            config.load_incluster_config(client_configuration=configuration)  # type: ignore[no-untyped-call]
            api_client = client.ApiClient(configuration)
        host = str(api_client.configuration.host)
        if s.kubernetes_expected_server and not host.endswith(s.kubernetes_expected_server):
            raise RuntimeError(
                f"refusing: the kubeconfig points at {host}, not *{s.kubernetes_expected_server}"
            )
        cache = discovery_cache_path(host)
        dyn = dynamic.DynamicClient(api_client, cache_file=str(cache))  # type: ignore[no-untyped-call]
        return _Clients(api_client, dyn, client.CoreV1Api(api_client))

    async def _ready(self) -> _Clients:
        if self._clients is not None:
            return self._clients
        async with self._lock:
            if self._clients is not None:
                return self._clients
            now = time.monotonic()
            if now < self._failed_until:
                raise KubernetesError(
                    0,
                    "Unreachable",
                    f"the cluster did not answer; next try in {self._failed_until - now:.0f}s",
                )
            try:
                async with asyncio.timeout(self._connect_timeout):
                    self._clients = await asyncio.to_thread(self._build)
            except RuntimeError:
                raise
            except (TimeoutError, ApiException, DynamicApiError, *UNREACHABLE) as exc:
                self._failed_until = time.monotonic() + self._fail_backoff
                self._fail_backoff = min(60.0, self._fail_backoff * 2)
                if isinstance(exc, ApiException | DynamicApiError):
                    raise _error(exc) from None
                raise KubernetesError(0, "Unreachable", "the cluster did not answer") from None
            self._fail_backoff = 2.0
            return self._clients

    async def _call(self, fn: Callable[[_Clients], T]) -> T:
        clients = await self._ready()
        try:
            async with asyncio.timeout(self._timeout + 5):
                return await asyncio.to_thread(fn, clients)
        except (ApiException, DynamicApiError, ResourceNotFoundError) as exc:
            raise _error(exc) from None
        except (TimeoutError, *UNREACHABLE):
            raise KubernetesError(0, "Unreachable", "the cluster did not answer") from None

    @staticmethod
    def _resource(clients: _Clients, api_version: str, kind: str) -> Any:
        return clients.dynamic.resources.get(api_version=api_version, kind=kind)

    async def apply(self, manifest: Manifest) -> Manifest:
        ref = ObjectRef.of(manifest)

        def run(c: _Clients) -> Manifest:
            result = self._resource(c, ref.api_version, ref.kind).server_side_apply(
                body=manifest,
                name=ref.name,
                namespace=ref.namespace,
                field_manager=self._settings.kubernetes_field_manager,
                force_conflicts=True,
                _request_timeout=self._timeout,
            )
            out: Manifest = result.to_dict()
            return out

        return await self._call(run)

    async def create(self, manifest: Manifest) -> bool:
        ref = ObjectRef.of(manifest)

        def run(c: _Clients) -> None:
            self._resource(c, ref.api_version, ref.kind).create(
                body=manifest,
                namespace=ref.namespace,
                field_manager=self._settings.kubernetes_field_manager,
                _request_timeout=self._timeout,
            )

        try:
            await self._call(run)
        except KubernetesError as exc:
            if exc.status == 409:
                return False
            raise
        return True

    async def get(self, ref: ObjectRef) -> Manifest | None:
        def run(c: _Clients) -> Manifest:
            out: Manifest = (
                self._resource(c, ref.api_version, ref.kind)
                .get(name=ref.name, namespace=ref.namespace, _request_timeout=self._timeout)
                .to_dict()
            )
            return out

        try:
            return await self._call(run)
        except KubernetesError as exc:
            if exc.not_found:
                return None
            raise

    async def list_objects(
        self, api_version: str, kind: str, *, namespace: str | None = None, labels: str = ""
    ) -> list[Manifest]:
        def run(c: _Clients) -> list[Manifest]:
            resource = self._resource(c, api_version, kind)
            kwargs: dict[str, Any] = {"_request_timeout": self._timeout}
            if labels:
                kwargs["label_selector"] = labels
            if namespace is not None and resource.namespaced:
                kwargs["namespace"] = namespace
            items = resource.get(**kwargs).to_dict().get("items", [])
            return [{"apiVersion": api_version, "kind": kind, **item} for item in items]

        return await self._call(run)

    async def delete(self, ref: ObjectRef) -> bool:
        def run(c: _Clients) -> None:
            self._resource(c, ref.api_version, ref.kind).delete(
                name=ref.name,
                namespace=ref.namespace,
                body={"propagationPolicy": "Background"},
                _request_timeout=self._timeout,
            )

        try:
            await self._call(run)
        except KubernetesError as exc:
            if exc.not_found:
                return False
            raise
        return True

    async def create_token(
        self, namespace: str, service_account: str, *, seconds: int, audiences: list[str] | None
    ) -> str:
        body = client.AuthenticationV1TokenRequest(
            spec=client.V1TokenRequestSpec(expiration_seconds=seconds, audiences=audiences or [])
        )

        def run(c: _Clients) -> Any:
            return partial(
                c.core.create_namespaced_service_account_token,
                service_account,
                namespace,
                body,
                _request_timeout=self._timeout,
            )()

        result = await self._call(run)
        if result.status is None or not result.status.token:
            raise KubernetesError(500, "NoToken", "the API returned no token")
        return str(result.status.token)

    async def server(self) -> tuple[str, str | None]:
        def run(c: _Clients) -> tuple[str, str | None]:
            cfg = c.api.configuration
            ca = (
                base64.b64encode(Path(cfg.ssl_ca_cert).read_bytes()).decode()
                if cfg.ssl_ca_cert
                else None
            )
            return str(cfg.host), ca

        return await self._call(run)
