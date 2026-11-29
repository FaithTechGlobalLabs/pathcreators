"""What a reconciler is, and how reconcilers are found.

A reconciler owns one *part* of a team's environment (``namespace``, ``database``; later
``quotas``, ``repo``). It is a private module in ``pathcreators/orchestrator/reconcilers/``
that registers a factory::

    # pathcreators/orchestrator/reconcilers/namespace.py
    from pathcreators.orchestrator.framework import PartResult, ReconcileContext, register

    class NamespaceReconciler:
        part = "namespace"
        title = "Hosting space"
        depends_on: tuple[str, ...] = ()

        async def reconcile(self, ctx: ReconcileContext) -> PartResult:
            ...  # idempotent: converge, never duplicate
            return PartResult(details={"namespace": ctx.spec.namespace})

        async def teardown(self, ctx: ReconcileContext) -> None:
            ...  # idempotent: already gone is success

    register(NamespaceReconciler)   # a class with ``part`` and ``depends_on`` attributes

Rules for ``reconcile``:

* **Idempotent.** It is run again after any failure, on retry and on re-provision. It
  converges on the desired state and never creates a second copy (PROV-02).
* **Raise ``ReconcileError``** with a message a person can act on. Anything else is reported
  as an unexpected error (type name only, since driver messages can hold connection details).
  ``retryable=False`` skips the automatic retries (a missing setting won't fix itself).
* **Return non-secret details** for the console (names, references). Secrets go to the
  cluster, never into the platform database or the logs.

``teardown`` removes what ``reconcile`` made, for a team withdrawn or rejected before the
event. It runs in reverse dependency order, follows the same retry rules, and treats "already
gone" as success.

**Team-requested parts** (``requested = True``, E07.S2: the repository). Most parts are
provisioned as soon as the team is approved. A requested part isn't: it has no row until the team
asks for it (``service.request_part``, the leader's **Create repository**), which moves the
environment from ``AwaitingRepo`` to ``CreatingRepo``. From then on it runs like any other part
(attempts, backoff, retry, re-provision, teardown), and when it succeeds the environment is
``Ready`` (§6.2). The attribute is optional; without it a part is provisioned.
"""

from __future__ import annotations

import importlib
import pkgutil
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from pathcreators.orchestrator.state.machine import PartState

if TYPE_CHECKING:
    from pathcreators.db.session import Database


@dataclass(frozen=True)
class EnvironmentSpec:
    """The desired environment of one team, as the reconcilers see it."""

    environment_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID
    team_name: str
    event_name: str
    namespace: str
    database_name: str
    database_size_limit_mb: int | None = None
    database_size_state: str | None = None
    """What the size job last did (``stopped`` keeps the role's connection limit at 0)."""


@dataclass(frozen=True)
class ReconcileContext:
    spec: EnvironmentSpec
    attempt: int
    """1 for the first attempt since the part was last queued."""
    reprovision: bool = False
    """A person asked to re-provision this part (it had succeeded before)."""
    parts: Mapping[str, PartState] = field(default_factory=dict)
    details: Mapping[str, Any] = field(default_factory=dict)
    """This part's details as they were before the attempt (what the last success returned,
    plus what a request recorded)."""
    database: Database | None = None
    """The platform database, for parts that keep records of their own (the repository's
    invitations). The engine's session is never shared: open your own."""


@dataclass(frozen=True)
class PartResult:
    details: dict[str, Any] = field(default_factory=dict)
    """Shown on the console. Never secret values."""
    db_secret_ref: str | None = None
    """For the database part: where the connection Secret is (``namespace/name``)."""


class ReconcileError(Exception):
    """A step failed in a way a person can understand (``message`` is shown on the console)."""

    def __init__(self, message: str, *, retryable: bool = True, reason: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.reason = reason
        """A short machine-readable cause (``repo_missing``), kept with a failed close step
        for the report."""


class Reconciler(Protocol):
    part: str
    title: str
    depends_on: tuple[str, ...]
    # Optional: ``requested: bool`` (see the module docstring), read with ``is_requested``.

    async def reconcile(self, ctx: ReconcileContext) -> PartResult: ...

    async def teardown(self, ctx: ReconcileContext) -> None: ...


@dataclass(frozen=True)
class PeriodicJob:
    """A job a reconciler module needs on a timer (e.g. the database size check). ``run``
    gets the orchestrator, for its database session and settings."""

    name: str
    every: float
    run: Callable[[Any], Awaitable[None]]


def is_requested(reconciler: object) -> bool:
    """True for a team-requested part (see the module docstring)."""
    return bool(getattr(reconciler, "requested", False))


ReconcilerFactory = Callable[[], Reconciler]
"""A reconciler class (or a factory with the same ``part`` and ``depends_on`` attributes).
The API reads those attributes without building anything, since it holds no credentials."""

_registry: list[ReconcilerFactory] = []
RECONCILERS_PACKAGE = "pathcreators.orchestrator.reconcilers"


def register(factory: ReconcilerFactory) -> ReconcilerFactory:
    """Register a reconciler class or zero-argument factory (at import time)."""
    if factory not in _registry:
        _registry.append(factory)
    return factory


def _import_reconcilers() -> None:
    package = importlib.import_module(RECONCILERS_PACKAGE)
    for info in pkgutil.iter_modules(package.__path__, prefix=f"{RECONCILERS_PACKAGE}."):
        importlib.import_module(info.name)


def discover_reconcilers() -> list[Reconciler]:
    """Import every module under ``orchestrator/reconcilers/``, build each registered
    reconciler and return them in dependency order (the worker)."""
    _import_reconcilers()
    return order_reconcilers([factory() for factory in _registry])


@dataclass(frozen=True)
class PartInfo:
    part: str
    depends_on: tuple[str, ...]
    requested: bool = False


class _HasPart(Protocol):
    @property
    def part(self) -> str: ...

    @property
    def depends_on(self) -> tuple[str, ...]: ...


def registered_parts(*, include_requested: bool = False) -> list[str]:
    """The part names, in dependency order, without building any reconciler (the API). By
    default only the parts provisioned on approval; ``include_requested`` adds the
    team-requested ones."""
    _import_reconcilers()
    infos = [
        PartInfo(getattr(f, "part"), tuple(getattr(f, "depends_on", ())), is_requested(f))  # noqa: B009
        for f in _registry
    ]
    return [r.part for r in order_reconcilers(infos) if include_requested or not r.requested]


def requested_parts() -> list[str]:
    """The team-requested part names (the API)."""
    _import_reconcilers()
    return sorted(getattr(f, "part") for f in _registry if is_requested(f))  # noqa: B009


def order_reconcilers[R: _HasPart](reconcilers: Sequence[R]) -> list[R]:
    """Dependencies first; raises on duplicates, unknown dependencies or cycles."""
    by_part: dict[str, R] = {}
    for r in reconcilers:
        if r.part in by_part:
            raise ValueError(f"two reconcilers for part {r.part!r}")
        by_part[r.part] = r
    ordered: list[R] = []
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(part: str, chain: tuple[str, ...]) -> None:
        if part in done:
            return
        if part in visiting:
            raise ValueError(f"reconciler dependency cycle: {' -> '.join((*chain, part))}")
        if part not in by_part:
            raise ValueError(f"{chain[-1]!r} depends on unknown part {part!r}")
        visiting.add(part)
        for dep in by_part[part].depends_on:
            visit(dep, (*chain, part))
        visiting.discard(part)
        done.add(part)
        ordered.append(by_part[part])

    for r in sorted(reconcilers, key=lambda r: r.part):
        visit(r.part, ())
    return ordered
