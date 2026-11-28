"""Module discovery shared by every backend extension point.

``pkgutil`` only sees folders that have an ``__init__.py``. A feature folder created without
one (``domain/events/models.py`` with no ``domain/events/__init__.py``) would be skipped
*silently*: its tables never reach Alembic, its settings never reach the guard tests.
``walk_modules`` therefore checks the tree first and raises ``MissingInitError`` listing
every folder that holds Python code but is not a package.
"""

from __future__ import annotations

import os
import pkgutil
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType

# Alembic's script folder: env.py and versions/*.py are loaded by Alembic, not imported.
NOT_PACKAGES = ("pathcreators.db.migrations",)


class MissingInitError(RuntimeError):
    """A folder under a discovered package holds ``.py`` files but has no ``__init__.py``."""


def _dotted(root: Path, folder: Path, package: str) -> str:
    rel = folder.relative_to(root)
    return ".".join((package, *rel.parts)) if rel.parts else package


def _is_skipped(name: str, skip: Iterable[str]) -> bool:
    return any(name == s or name.startswith(s + ".") for s in skip)


def folders_missing_init(package: ModuleType, skip: Iterable[str] = NOT_PACKAGES) -> list[str]:
    """Folders (as dotted names) under ``package`` that pkgutil would silently skip.

    A folder needs ``__init__.py`` if it, or any folder below it, contains a ``.py`` file.
    """
    skip = tuple(skip)
    missing: set[str] = set()
    for root_str in package.__path__:
        root = Path(root_str)
        for dirpath, dirnames, filenames in os.walk(root):
            folder = Path(dirpath)
            name = _dotted(root, folder, package.__name__)
            if _is_skipped(name, skip):
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d != "__pycache__" and not d.startswith(".")]
            if not any(f.endswith(".py") for f in filenames):
                continue
            # This folder and every parent up to the root must be packages.
            current = folder
            while current != root:
                if not (current / "__init__.py").is_file():
                    missing.add(_dotted(root, current, package.__name__))
                current = current.parent
    return sorted(missing)


def ensure_packages(package: ModuleType, skip: Iterable[str] = NOT_PACKAGES) -> None:
    missing = folders_missing_init(package, skip)
    if missing:
        paths = ", ".join(m.replace(".", "/") + "/__init__.py" for m in missing)
        raise MissingInitError(
            f"These folders hold Python modules but are not packages, so discovery would skip "
            f"them silently. Add an (empty) __init__.py: {paths}"
        )


def walk_modules(package: ModuleType, skip: Iterable[str] = NOT_PACKAGES) -> list[str]:
    """Every module and package below ``package`` (dotted names, sorted), after
    ``ensure_packages``. Subpackages are imported to be walked, as with ``pkgutil``."""
    skip = tuple(skip)
    ensure_packages(package, skip)
    prefix = package.__name__ + "."
    return sorted(
        info.name
        for info in pkgutil.walk_packages(package.__path__, prefix=prefix)
        if not _is_skipped(info.name, skip)
    )
