"""Repository names (GIT-01, ADR-004 "Create").

The suggestion is ``<event>-<team>-<key>``: readable slugs, and a short key from the team's
immutable id, so slug pairs such as event ``bn1`` + team ``x-lumen`` and event ``bn1-x`` + team
``lumen`` can't collide. The leader may change it. Names are lower case (GitHub compares them
without case, and container image names must be lower case), letters, digits and single
hyphens, 3 to 60 characters. The platform database keeps them unique; a name GitHub already has
for something else gets ``-2``, ``-3``... when the repository is created.
"""

from __future__ import annotations

import re
import uuid

from pathcreators.orchestrator.state.names import slug
from pathcreators.team_repos.models import REPO_NAME_MAX_LENGTH

MIN_LENGTH = 3
KEY_LENGTH = 6
SLUG_LENGTH = 16
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class RepoNameError(ValueError):
    """The name can't be used; the message says why, for the leader."""


def suggest_name(*, event_name: str, team_name: str, team_id: uuid.UUID) -> str:
    parts = [s for s in (slug(event_name, SLUG_LENGTH), slug(team_name, SLUG_LENGTH)) if s]
    return "-".join([*parts, team_id.hex[:KEY_LENGTH]])


def clean_name(raw: str, *, reserved: frozenset[str] = frozenset()) -> str:
    """The name to use for what the leader typed, or ``RepoNameError``."""
    name = raw.strip().lower()
    if not name:
        raise RepoNameError("Give the repository a name.")
    if len(name) < MIN_LENGTH or len(name) > REPO_NAME_MAX_LENGTH:
        raise RepoNameError(
            f"Use between {MIN_LENGTH} and {REPO_NAME_MAX_LENGTH} characters for the name."
        )
    if not _NAME.fullmatch(name):
        raise RepoNameError(
            "Use only lower-case letters, numbers and single hyphens, like bn1-lumen. No "
            "spaces, and no hyphen at the start or end."
        )
    if name in reserved:
        raise RepoNameError("That name is kept for PathCreators. Pick another one.")
    return name


def with_suffix(name: str, n: int) -> str:
    """``name-n``, shortened to fit."""
    suffix = f"-{n}"
    return name[: REPO_NAME_MAX_LENGTH - len(suffix)].rstrip("-") + suffix
