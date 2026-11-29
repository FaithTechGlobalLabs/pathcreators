"""The Kubernetes and Postgres names of one team's environment (ADR-005 "Names").

Slugs alone collide: event "bn1" + team "x-lumen" and event "bn1-x" + team "lumen" both give
"bn1-x-lumen". So every name *ends in the team's id* (a UUID, unique across all events), and
the readable slugs in front are only for people. Two teams can never get the same name, and
the names never change: they are worked out once, stored on the ``TeamEnvironment`` row, and
read from there afterwards (a renamed team keeps its namespace).

* namespace ``<prefix><event>-<team>-<id>``, at most 63 characters (a DNS label);
* database and role ``<prefix><event>_<team>_<id>``, at most 63 bytes (a Postgres
  identifier), lower case so it never needs quoting by people.

The prefixes are settings: ``team-`` and ``t_`` in every real environment, and something like
``pc-e07s1-`` / ``pc_e07s1_`` for integration tests on a shared cluster, so the test's objects
are easy to find and clean up.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass

K8S_MAX = 63
PG_MAX = 63
SLUG_MAX = 12

_K8S_PREFIX = re.compile(r"^[a-z]([a-z0-9-]*[a-z0-9-])?$")
_PG_PREFIX = re.compile(r"^[a-z_][a-z0-9_]*$")


def slug(text: str, max_length: int = SLUG_MAX) -> str:
    """Lower-case ASCII letters and digits joined by single hyphens, at most ``max_length``.

    Empty when nothing usable is left (an all-emoji name); the id still makes the name unique.
    """
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_text.lower())
    out = "-".join(words)[:max_length].strip("-")
    return out


@dataclass(frozen=True)
class TeamNames:
    namespace: str
    database: str
    """The database and its login role share this name."""
    key: str
    """The team id without hyphens: the part that makes the names unique."""

    @property
    def role(self) -> str:
        return self.database


def team_names(
    *,
    team_id: uuid.UUID,
    event_name: str,
    team_name: str,
    namespace_prefix: str = "team-",
    database_prefix: str = "t_",
) -> TeamNames:
    if not _K8S_PREFIX.match(namespace_prefix) or not namespace_prefix.endswith("-"):
        raise ValueError(f"namespace prefix {namespace_prefix!r} must be a DNS label ending '-'")
    if not _PG_PREFIX.match(database_prefix) or not database_prefix.endswith("_"):
        raise ValueError(f"database prefix {database_prefix!r} must be lower-case, ending '_'")
    key = team_id.hex
    namespace = _join(namespace_prefix, event_name, team_name, key, "-", K8S_MAX)
    database = _join(database_prefix, event_name, team_name, key, "_", PG_MAX)
    return TeamNames(namespace=namespace, database=database, key=key)


def _join(prefix: str, event: str, team: str, key: str, sep: str, limit: int) -> str:
    # Room for the two slugs once the prefix, the key and the separators are counted.
    room = limit - len(prefix) - len(key) - 2 * len(sep)
    per_slug = max(0, min(SLUG_MAX, room // 2))
    parts = [s for s in (slug(event, per_slug), slug(team, per_slug)) if s]
    if room <= 0:
        parts = []
    readable = sep.join(p.replace("-", sep) for p in parts)
    name = f"{prefix}{readable}{sep}{key}" if readable else f"{prefix}{key}"
    if len(name) > limit:  # only with a very long prefix
        raise ValueError(f"prefix {prefix!r} leaves no room for the team id")
    return name
