"""Where the real ``creator`` keeps its files under a test's throwaway HOME.

Creator uses Go's ``os.UserConfigDir`` and ``os.UserCacheDir`` (``cli/internal/config``,
``cli/cmd/launch.go``). On Linux they follow ``XDG_CONFIG_HOME`` / ``XDG_CACHE_HOME`` (the tests
set them to ``~/.config`` and ``~/.cache``); on macOS they are always under ``~/Library``, and
the folder is named ``PathCreators``.
"""

from __future__ import annotations

import sys
from pathlib import Path


def config_dir(home: Path) -> Path:
    """Creator's own folder (config.json, credentials.json, plugins/)."""
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "PathCreators"
    return home / ".config" / "pathcreators"


def cache_dir(home: Path) -> Path:
    """Creator's cache folder (session-settings.json, sessions.jsonl)."""
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "PathCreators"
    return home / ".cache" / "pathcreators"
