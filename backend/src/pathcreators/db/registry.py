"""Model discovery for Alembic: import every ``models`` module under ``pathcreators``.

Features add tables by adding ``<feature>/models.py`` (or a ``models/`` package). There is
no central import list to edit.
"""

from __future__ import annotations

import importlib

import pathcreators
from pathcreators.discovery import walk_modules


def import_all_models() -> list[str]:
    """Import every ``*.models`` module and return their names (sorted).

    Raises ``MissingInitError`` if a folder with Python code lacks ``__init__.py``, instead
    of silently leaving its models out of migrations.
    """
    imported: list[str] = []
    for name in walk_modules(pathcreators):
        if name.rsplit(".", 1)[-1] == "models":
            importlib.import_module(name)
            imported.append(name)
    return imported
