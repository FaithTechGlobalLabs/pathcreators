"""The personal-data extension point: retention policies and per-person sources.

A feature that stores personal data adds one private file, ``<feature>/personal_data.py``,
anywhere under ``backend/src/pathcreators/``; nothing central is edited. For example the usage
records E06.S3 is building::

    # backend/src/pathcreators/gateway/metering/personal_data.py
    from pathcreators.privacy import personal_data_source, retention_policy


    @retention_policy(
        "usage.records",
        description="Per-request usage rows, 90 days after the event ends "
        "(PATHCREATORS_METERING_USAGE_DAYS).",
    )
    async def usage_retention(db: AsyncSession, now: datetime) -> int:
        result = await db.execute(delete(UsageRow).where(...).returning(UsageRow.id))
        return len(result.all())


    async def export_usage(db: AsyncSession, user_id: uuid.UUID) -> object:
        return [...]  # JSON-like: what the member's export shows


    personal_data_source("usage", export=export_usage)

* A **retention policy** deletes or anonymises rows past their period and returns how many it
  touched. The worker's ``privacy.retention`` job runs every policy (hourly by default), each in
  its own transaction, and audits the count. It must not commit (the runner commits, or rolls
  back for ``--dry-run``) and must be idempotent.
* A **personal-data source** adds a section to a member's export and, with ``erase``, removes
  what account deletion wouldn't. Account deletion deletes the ``users`` row, so a table with a
  foreign key to ``users.id`` already follows its ``ON DELETE`` (``CASCADE`` deletes the rows,
  ``SET NULL`` keeps them without the person); ``erase`` is for data keyed on the person
  without such a key. ``erase`` runs inside the deletion's transaction and must not commit.

Every module called ``personal_data`` is imported by ``load_personal_data()`` (the worker job,
the API and the CLI call it), the way ``load_jobs`` finds ``jobs`` modules. A module that fails
to import raises.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from importlib import import_module
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.discovery import walk_modules

MODULE_NAME = "personal_data"

PolicyFunction = Callable[[AsyncSession, datetime], Awaitable[int]]
ExportFunction = Callable[[AsyncSession, uuid.UUID], Awaitable[Any]]
EraseFunction = Callable[[AsyncSession, uuid.UUID], Awaitable[int]]


class DuplicateNameError(ValueError):
    pass


@dataclass(frozen=True)
class RetentionPolicy:
    name: str
    """Dotted, stable: it names the policy in the audit log and on the command line."""
    description: str
    """What goes, and when, in plain words (shown by ``python -m pathcreators.privacy
    policies``)."""
    run: PolicyFunction
    scheduled: bool = True
    """False for a policy another job already runs on its own schedule (the auth purge):
    the CLI still runs it, the ``privacy.retention`` job doesn't."""
    dry_run_safe: bool = True
    """False if ``run`` commits by itself, so ``--dry-run`` skips it."""


@dataclass(frozen=True)
class PersonalDataSource:
    name: str
    export: ExportFunction | None = None
    erase: EraseFunction | None = None


class _Registry[T: (RetentionPolicy, PersonalDataSource)]:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._by_name: dict[str, T] = {}

    def add(self, item: T) -> None:
        existing = self._by_name.get(item.name)
        if existing is not None and existing != item:
            raise DuplicateNameError(f"two {self.kind}s are called {item.name!r}")
        self._by_name[item.name] = item

    def remove(self, name: str) -> None:
        self._by_name.pop(name, None)

    def all(self) -> list[T]:
        return [self._by_name[n] for n in sorted(self._by_name)]


policies: _Registry[RetentionPolicy] = _Registry("retention policy")
sources: _Registry[PersonalDataSource] = _Registry("personal-data source")


def retention_policy(
    name: str, *, description: str, scheduled: bool = True, dry_run_safe: bool = True
) -> Callable[[PolicyFunction], PolicyFunction]:
    """Register the decorated coroutine as a retention policy (see the module docstring)."""

    def register(function: PolicyFunction) -> PolicyFunction:
        policies.add(RetentionPolicy(name, description, function, scheduled, dry_run_safe))
        return function

    return register


def personal_data_source(
    name: str, *, export: ExportFunction | None = None, erase: EraseFunction | None = None
) -> None:
    """Add a section to the member's export and/or a step to account deletion."""
    if export is None and erase is None:
        raise ValueError("a personal-data source needs export, erase or both")
    sources.add(PersonalDataSource(name, export, erase))


_loaded = False


def load_personal_data(*, force: bool = False) -> list[str]:
    """Import every ``personal_data`` module under ``pathcreators`` (once per process)."""
    global _loaded
    if _loaded and not force:
        return []
    import pathcreators

    imported = []
    for module in walk_modules(pathcreators):
        if module.split(".")[-1] == MODULE_NAME:
            import_module(module)
            imported.append(module)
    _loaded = True
    return imported
