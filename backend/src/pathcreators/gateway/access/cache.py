"""A small time-bounded cache for the access lookups, safe against stale re-caching.

A lookup takes a ``ticket()`` before it reads the database and hands it back to ``put``. Every
``drop`` (an invalidation from ``invalidation.py``) moves the generation on, so the answer of
a lookup that started *before* the invalidation is returned to its caller but never cached:
a slow query can't put back the answer the invalidation just removed. The generation is one
per cache rather than per key; a drop therefore also stops unrelated lookups in flight from
caching, which costs at most one extra query each.
"""

from __future__ import annotations

from collections.abc import Callable


class VersionedCache[K, V]:
    def __init__(self, ttl_seconds: float, clock: Callable[[], float]) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._entries: dict[K, tuple[float, V]] = {}
        self._generation = 0

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: K) -> tuple[bool, V | None]:
        hit = self._entries.get(key)
        if hit is not None and self._clock() < hit[0]:
            return True, hit[1]
        return False, None

    def ticket(self) -> int:
        """Take before reading the database; pass to ``put``."""
        return self._generation

    def put(self, key: K, value: V, ticket: int) -> V:
        """Cache ``value`` unless something was dropped since ``ticket``. Returns ``value``."""
        if self._ttl > 0 and ticket == self._generation:
            self._entries[key] = (self._clock() + self._ttl, value)
        return value

    def drop(self, keep: Callable[[K], bool] | None = None) -> None:
        """Drop every entry, or those for which ``keep`` is false."""
        self._generation += 1
        if keep is None:
            self._entries.clear()
            return
        for key in [k for k in self._entries if not keep(k)]:
            self._entries.pop(key, None)

    def drop_values(self, keep: Callable[[V], bool]) -> None:
        """Drop the entries whose value ``keep`` rejects."""
        self._generation += 1
        for key in [k for k, (_, v) in self._entries.items() if not keep(v)]:
            self._entries.pop(key, None)
