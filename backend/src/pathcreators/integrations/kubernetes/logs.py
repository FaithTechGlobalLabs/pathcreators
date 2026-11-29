"""Recent app logs from a team namespace (E10.S2, HOST-05), read as that namespace's own
``deploy`` ServiceAccount.

The orchestrator's identity has no right to read pods or logs (``…team-admin``), and nothing
else in the platform holds a cluster token. What it may do in every team namespace is mint a
short-lived token for the ``deploy`` ServiceAccount (E07.S2). That identity can read pods and
``pods/log`` **in its own namespace only** (``…team-deploy``). So ``DeployTokenLogReader``
mints one (10 minutes, cached with its API client until two thirds of it are used) and reads
with it: Kubernetes itself keeps a read for team A inside team A's namespace, whatever the
caller asks.

**Keeping the end.** The API server bounds a read with ``tailLines``; ``limitBytes`` would cut
from the *start* of those lines and lose the newest ones (the crash). So each read asks for the
last lines with only a large safety cap (``SAFETY_BYTES``), and ``tail_text`` keeps the last
``limit_bytes`` here, at a line boundary. A container that restarted (a crash loop) also gives
its previous run's last lines, which is where the error is.

**Never starving anyone.** The client is blocking, so reads run on this reader's own small
thread pool (``workers``), never on the event loop's default executor that
``DynamicKubernetesApi`` and the orchestrator use. A namespace read stops starting new
requests once its ``deadline`` passes, and every request has the client timeout.

Nothing here reads Secrets, env values or pod specs beyond names and states.
"""

from __future__ import annotations

import asyncio
import base64
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from pathcreators.integrations.kubernetes.api import KubernetesApi, KubernetesError
from pathcreators.integrations.kubernetes.settings import KubernetesSettings

LOG_READER_ACCOUNT = "deploy"
"""The team namespace's ServiceAccount whose rights bound every log read."""
TOKEN_SECONDS = 600  # the API server's minimum
SAFETY_BYTES = 4 * 1024 * 1024
"""Asked of the API server per container: a guard against absurd lines, never the bound."""


@dataclass(frozen=True)
class ContainerLog:
    """The last lines of one container (or of its previous run, after a restart)."""

    pod: str
    container: str
    text: str
    previous: bool = False
    """True: the run before the latest restart (a crash's last words)."""
    init: bool = False
    """An init container (the template's database migration)."""
    truncated: bool = False
    """Older lines were left out to keep within the byte limit."""


@dataclass(frozen=True)
class PodState:
    pod: str
    phase: str
    ready: bool
    restarts: int
    reason: str | None = None
    """Why a container isn't running (``CrashLoopBackOff``, ``ImagePullBackOff``...)."""
    started_at: str | None = None


@dataclass
class NamespaceLogs:
    pods: list[PodState] = field(default_factory=list)
    logs: list[ContainerLog] = field(default_factory=list)


class TeamLogReader(Protocol):
    async def recent_logs(
        self,
        namespace: str,
        *,
        tail_lines: int,
        limit_bytes: int,
        max_pods: int,
        deadline: float | None = None,
    ) -> NamespaceLogs:
        """The states and last lines of the pods in one team namespace; no new request starts
        after ``deadline`` (``time.monotonic()``). Raises ``KubernetesError``."""


def tail_text(text: str, tail_lines: int, limit_bytes: int) -> tuple[str, bool]:
    """The **last** ``tail_lines`` lines within ``limit_bytes`` (UTF-8), whole lines only.
    Returns the text and whether anything was left out."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    cut = len(lines) > tail_lines
    lines = lines[-tail_lines:]
    kept: list[str] = []
    size = 0
    for line in reversed(lines):
        need = len(line.encode()) + 1
        if size + need > limit_bytes:
            cut = True
            if not kept:  # one line longer than the limit: keep its end
                kept.append(line.encode()[-(limit_bytes - 1) :].decode(errors="ignore"))
            break
        kept.append(line)
        size += need
    kept.reverse()
    return ("\n".join(kept) + "\n") if kept else "", cut


def _reason(status: Any) -> str | None:
    for cs in [*(status.init_container_statuses or []), *(status.container_statuses or [])]:
        state = cs.state
        if state is not None and state.waiting is not None and state.waiting.reason:
            return str(state.waiting.reason)
        if state is not None and state.terminated is not None and state.terminated.exit_code:
            return str(state.terminated.reason or "Error")
    return None


class DeployTokenLogReader:
    """``TeamLogReader`` with the team's ``deploy`` ServiceAccount (see the module docs)."""

    def __init__(
        self,
        api: KubernetesApi,
        settings: KubernetesSettings | None = None,
        *,
        workers: int = 4,
    ) -> None:
        self._api = api
        self._timeout = (settings or KubernetesSettings()).kubernetes_request_timeout_seconds
        self._clients: dict[str, tuple[Any, float]] = {}
        self._server: tuple[str, str | None] | None = None
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="pc-team-logs")

    def forget(self, namespace: str) -> None:
        found = self._clients.pop(namespace, None)
        if found is not None:
            found[0].api_client.close()

    def close(self) -> None:
        for namespace in list(self._clients):
            self.forget(namespace)
        self._pool.shutdown(wait=False, cancel_futures=True)

    async def _core(self, namespace: str) -> Any:
        """A client for ``namespace``'s deploy identity, reused until its token is two-thirds
        used (then a new token and client)."""
        cached = self._clients.get(namespace)
        now = time.monotonic()
        if cached is not None and cached[1] > now:
            return cached[0]
        self.forget(namespace)
        if self._server is None:
            self._server = await self._api.server()
        host, ca_b64 = self._server
        token = await self._api.create_token(
            namespace, LOG_READER_ACCOUNT, seconds=TOKEN_SECONDS, audiences=None
        )
        configuration = client.Configuration(host=host)
        configuration.api_key = {"authorization": token}
        configuration.api_key_prefix = {"authorization": "Bearer"}
        if ca_b64:
            configuration.ca_cert_data = base64.b64decode(ca_b64).decode()
        core = client.CoreV1Api(client.ApiClient(configuration))
        self._clients[namespace] = (core, now + TOKEN_SECONDS * 2 / 3)
        return core

    async def recent_logs(
        self,
        namespace: str,
        *,
        tail_lines: int,
        limit_bytes: int,
        max_pods: int,
        deadline: float | None = None,
    ) -> NamespaceLogs:
        core = await self._core(namespace)
        stop = deadline if deadline is not None else time.monotonic() + self._timeout * 3
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(
            self._pool, self._read, core, namespace, tail_lines, limit_bytes, max_pods, stop
        )
        try:
            # A little after the deadline: the thread finishes its current request (bounded by
            # the client timeout) and starts no other.
            return await asyncio.wait_for(future, timeout=max(1.0, stop - time.monotonic() + 1))
        except ApiException as exc:
            if exc.status == 401:
                self.forget(namespace)  # a revoked or expired token: mint a new one next time
            raise KubernetesError(int(exc.status or 0), str(exc.reason or "ApiException")) from None
        except (TimeoutError, OSError) as exc:
            raise KubernetesError(0, "Unreachable", type(exc).__name__) from None

    def _read(
        self,
        core: Any,
        namespace: str,
        tail_lines: int,
        limit_bytes: int,
        max_pods: int,
        deadline: float,
    ) -> NamespaceLogs:
        pods = core.list_namespaced_pod(namespace, _request_timeout=self._timeout).items
        # Newest first: the version just deployed is the interesting one.
        pods.sort(key=lambda p: p.metadata.creation_timestamp or 0, reverse=True)
        out = NamespaceLogs()
        for pod in pods[:max_pods]:
            name = pod.metadata.name
            status = pod.status
            statuses = list(status.container_statuses or [])
            out.pods.append(
                PodState(
                    pod=name,
                    phase=str(status.phase or "Unknown"),
                    ready=bool(statuses) and all(cs.ready for cs in statuses),
                    restarts=sum(int(cs.restart_count or 0) for cs in statuses),
                    reason=_reason(status),
                    started_at=status.start_time.isoformat() if status.start_time else None,
                )
            )
        for pod in pods[:max_pods]:
            name = pod.metadata.name
            statuses = list(pod.status.container_statuses or [])
            inits = list(pod.status.init_container_statuses or [])
            # The app's current run first, then a crash's previous run, then migrations.
            reads = [(c, False, False) for c in statuses]
            reads += [(c, False, True) for c in statuses if int(c.restart_count or 0) > 0]
            reads += [(c, True, False) for c in inits]
            reads += [(c, True, True) for c in inits if int(c.restart_count or 0) > 0]
            for cs, init, previous in reads:
                if time.monotonic() > deadline:
                    return out  # out of time: what was read so far
                raw = self._log(core, namespace, name, cs.name, previous, tail_lines)
                text, cut = tail_text(raw, tail_lines, limit_bytes)
                if text:
                    out.logs.append(ContainerLog(name, cs.name, text, previous, init, cut))
        return out

    def _log(
        self, core: Any, namespace: str, pod: str, container: str, previous: bool, tail_lines: int
    ) -> str:
        try:
            text = core.read_namespaced_pod_log(
                pod,
                namespace,
                container=container,
                previous=previous,
                tail_lines=tail_lines,
                limit_bytes=SAFETY_BYTES,
                timestamps=True,
                _request_timeout=self._timeout,
            )
        except ApiException as exc:
            if exc.status in (400, 404):  # not started yet, or no previous run
                return ""
            raise
        return str(text or "")


@dataclass
class FakeTeamLogReader:
    """In-memory ``TeamLogReader`` for tests, cutting like the real reader (``tail_text``). A
    namespace not in ``namespaces`` answers 403, as Kubernetes would for a token minted
    elsewhere."""

    namespaces: dict[str, NamespaceLogs] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    fail: KubernetesError | None = None

    def set(
        self, namespace: str, logs: Sequence[ContainerLog], pods: Sequence[PodState] = ()
    ) -> None:
        self.namespaces[namespace] = NamespaceLogs(list(pods), list(logs))

    async def recent_logs(
        self,
        namespace: str,
        *,
        tail_lines: int,
        limit_bytes: int,
        max_pods: int,
        deadline: float | None = None,
    ) -> NamespaceLogs:
        self.calls.append(namespace)
        if self.fail is not None:
            raise self.fail
        found = self.namespaces.get(namespace)
        if found is None:
            raise KubernetesError(403, "Forbidden", "not this namespace")
        logs = []
        for c in found.logs:
            text, cut = tail_text(c.text, tail_lines, limit_bytes)
            logs.append(ContainerLog(c.pod, c.container, text, c.previous, c.init, cut))
        return NamespaceLogs(found.pods[:max_pods], logs)
