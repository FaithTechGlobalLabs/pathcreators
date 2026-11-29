"""Where database copies are kept (E13.S2, D-10): privately, encrypted, never at a public
address.

``DumpStore`` is the interface; ``LocalDumpStore`` keeps files in a private folder (every
folder it creates 0700, files 0600). Copies are sealed before they reach the store
(``crypto.py``), so the store only ever holds ciphertext. At go-live this becomes object
storage (a private bucket), or a folder the API and the worker share; downloads always stream
through the API's authenticated, single-use, expiring link.

The folder is ``team_close_dump_dir``: an absolute path, required in staging and production.
Locally and in tests it defaults to ``.run/team-close-dumps``.

Keys look like ``<event id>/<team id>/<timestamp>.dump``: ids and digits only, never a name.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Protocol

import anyio

from pathcreators.settings import Environment, Settings, get_settings
from pathcreators.team_close.crypto import DumpKeys
from pathcreators.team_close.settings import TeamCloseSettings

KEY = re.compile(r"^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9A-Za-z._-]{1,80}$")
CHUNK = 64 * 1024
LOCAL_DEFAULT = ".run/team-close-dumps"
STAGING_MAX_AGE = 3600.0
"""Plaintext left in ``.staging`` longer than this (a worker that died mid-copy) is deleted."""


class DumpStoreError(RuntimeError):
    """The store isn't usable (setting missing or unsafe, bad key). Safe to show."""


def check_key(key: str) -> str:
    if not KEY.match(key) or ".." in key:
        raise DumpStoreError("not a dump key")
    return key


def dump_dir(settings: TeamCloseSettings, environment: Environment) -> Path:
    """The store's folder: ``team_close_dump_dir`` (absolute). Unset is allowed only locally
    and in tests."""
    configured = settings.team_close_dump_dir
    if configured is None:
        if environment in (Environment.LOCAL, Environment.TEST):
            return Path(LOCAL_DEFAULT).resolve()
        raise DumpStoreError(
            "PATHCREATORS_TEAM_CLOSE_DUMP_DIR isn't set: database copies need an absolute "
            "folder the API and the worker share (or object storage)."
        )
    path = Path(configured)
    if not path.is_absolute():
        raise DumpStoreError("PATHCREATORS_TEAM_CLOSE_DUMP_DIR must be an absolute path.")
    return path


def make_private_dirs(path: Path) -> Path:
    """Create ``path`` and any missing parents, each 0700 (whatever the umask)."""
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for folder in reversed(missing):
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
    return path


class DumpStore(Protocol):
    def staging(self) -> Path:
        """A private folder for a copy being made (same filesystem as the store)."""

    def clean_staging(self, older_than: float = STAGING_MAX_AGE) -> int:
        """Delete plaintext a copy left behind (older than ``older_than`` seconds)."""

    async def put(self, key: str, source: Path) -> int:
        """Move ``source`` (already sealed) into the store under ``key``; returns its size."""

    async def exists(self, key: str) -> bool: ...

    def stream(self, key: str) -> AsyncIterator[bytes]:
        """The stored (sealed) bytes, in chunks."""

    async def delete(self, key: str) -> None:
        """Gone already is fine."""


def check_private(path: Path) -> None:
    """Refuse a store folder others can read or enter (it holds the copies, even if sealed)."""
    if path.exists() and path.stat().st_mode & 0o077:
        raise DumpStoreError(
            f"The database copy folder {path} is readable by others: chmod 700 it."
        )


class LocalDumpStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        check_private(self.root)

    def clean_staging(self, older_than: float = STAGING_MAX_AGE) -> int:
        """Delete leftovers in ``.staging`` (plaintext from a copy that never finished). Only
        files older than ``older_than`` seconds: a copy running now is never touched."""
        folder = self.root / ".staging"
        if not folder.is_dir():
            return 0
        now = time.time()
        removed = 0
        for leftover in folder.iterdir():
            try:
                if leftover.is_file() and now - leftover.stat().st_mtime > older_than:
                    leftover.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        return removed

    def staging(self) -> Path:
        return make_private_dirs(self.root / ".staging")

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if self.root not in path.parents:
            raise DumpStoreError("not a dump key")
        return path

    async def put(self, key: str, source: Path) -> int:
        target = self._path(key)
        make_private_dirs(target.parent)
        os.chmod(source, 0o600)
        await anyio.to_thread.run_sync(shutil.move, source, target)
        return target.stat().st_size

    async def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    async def stream(self, key: str) -> AsyncIterator[bytes]:
        async with await anyio.open_file(self._path(key), "rb") as f:
            while chunk := await f.read(CHUNK):
                yield chunk

    async def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def dump_store(settings: TeamCloseSettings | None = None) -> DumpStore:
    settings = settings or get_settings(TeamCloseSettings)
    return LocalDumpStore(dump_dir(settings, get_settings(Settings).environment))


def staging_file(store: DumpStore, suffix: str = ".dump") -> Path:
    fd, name = tempfile.mkstemp(prefix="dump-", suffix=suffix, dir=store.staging())
    os.close(fd)
    return Path(name)


# --- sealed copies --------------------------------------------------------------------------


async def seal_into(store: DumpStore, keys: DumpKeys, key: str, plain: Path) -> int:
    """Encrypt ``plain`` and store it under ``key``. Returns the plaintext size."""
    sealed = staging_file(store, ".sealed")
    try:
        size = await asyncio.to_thread(keys.seal_file, plain, sealed, key)
        await store.put(key, sealed)
    finally:
        sealed.unlink(missing_ok=True)
    return size


async def open_chunks(store: DumpStore, keys: DumpKeys, key: str) -> AsyncIterator[bytes]:
    """The plaintext of a stored copy, streamed. Raises ``DumpCryptoError`` if it doesn't
    open or was cut short."""
    opener = keys.opener(key)
    async for chunk in store.stream(key):
        for plain in _drain(opener.feed(chunk)):
            yield plain
    opener.finish()


def _drain(frames: Iterator[bytes]) -> Iterator[bytes]:
    yield from frames


async def open_to_file(store: DumpStore, keys: DumpKeys, key: str, target: Path) -> int:
    size = 0
    async with await anyio.open_file(target, "wb") as out:
        async for chunk in open_chunks(store, keys, key):
            await out.write(chunk)
            size += len(chunk)
    return size
