"""Argon2id password hashes.

Parameters are OWASP's Argon2id baseline (19 MiB memory, 2 passes, 1 lane): about 30 ms on
one API core. Hashing runs in a worker thread so the event loop keeps serving, and at most
``MAX_CONCURRENT_HASHES`` run at once per process, so a burst of sign-ins at a venue can't
take more than ~80 MiB of the API pod's 512 MiB. Hashes carry their parameters
(``$argon2id$v=19$m=19456,t=2,p=1$…``), so raising them later only needs ``needs_rehash``:
the next successful sign-in stores a new hash.

Unknown addresses are checked against ``dummy_hash()`` (same parameters), so a wrong
address takes as long as a wrong password (no account enumeration by timing).
"""

from __future__ import annotations

import asyncio
import secrets
import weakref
from functools import cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from pathcreators.security.passwords.policy import normalise

TIME_COST = 2
MEMORY_COST_KIB = 19 * 1024
PARALLELISM = 1
MAX_CONCURRENT_HASHES = 4

_hasher = PasswordHasher(
    time_cost=TIME_COST,
    memory_cost=MEMORY_COST_KIB,
    parallelism=PARALLELISM,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)
_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _semaphore() -> asyncio.Semaphore:
    """One per event loop (a semaphore is bound to the loop it first waited on)."""
    loop = asyncio.get_running_loop()
    slots = _slots.get(loop)
    if slots is None:
        slots = _slots[loop] = asyncio.Semaphore(MAX_CONCURRENT_HASHES)
    return slots


def hash_password_sync(password: str) -> str:
    return _hasher.hash(normalise(password))


def verify_sync(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, normalise(password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


@cache
def dummy_hash() -> str:
    """A hash of a random value nobody knows, made once per process."""
    return _hasher.hash(secrets.token_urlsafe(32))


async def hash_password(password: str) -> str:
    async with _semaphore():
        return await asyncio.to_thread(hash_password_sync, password)


async def verify_password(stored_hash: str | None, password: str) -> bool:
    """True if ``password`` matches. ``None`` (no account, or no password) still does the
    full Argon2 work against the dummy hash, then answers False."""
    async with _semaphore():
        if stored_hash is None:
            await asyncio.to_thread(verify_sync, dummy_hash(), password)
            return False
        return await asyncio.to_thread(verify_sync, stored_hash, password)
