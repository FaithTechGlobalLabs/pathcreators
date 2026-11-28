"""HTTP API routers, auto-discovered.

To add endpoints, add a module or package under ``pathcreators/api/`` that exposes a
module-level ``router: fastapi.APIRouter`` (with its own ``prefix`` and ``tags``). The app
factory includes it automatically; no central list to edit. Example::

    # backend/src/pathcreators/api/events/__init__.py
    from fastapi import APIRouter

from pathcreators.discovery import ensure_packages

    router = APIRouter(prefix="/api/events", tags=["events"])

Modules whose name starts with ``_`` are skipped.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

from fastapi import APIRouter

from pathcreators.discovery import ensure_packages


def discover_routers(package: ModuleType | None = None) -> list[tuple[str, APIRouter]]:
    """Import every direct submodule of ``package`` and return its ``router``, sorted by name.

    Import errors are not swallowed: a broken router module should fail start-up loudly, and
    so does a router folder without ``__init__.py`` (``MissingInitError``).
    """
    pkg = package or importlib.import_module(__name__)
    ensure_packages(pkg)  # an api/<feature>/ folder without __init__.py fails loudly
    found: list[tuple[str, APIRouter]] = []
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{pkg.__name__}.{info.name}")
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            found.append((module.__name__, router))
    return found
