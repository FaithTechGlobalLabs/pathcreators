"""Miro for team boards (E08.S1, ADR-007: a board per team from our own template, or a frame per
team on one shared board, switched per event).

- ``client``   ``MiroClient``: the REST v2 calls we use, with rate-limit and retry handling
- ``boards``   ``TeamBoards``: copy the template, share it by link, embed it, frame a shared board
- ``runtime``  the process's ``TeamBoards`` (``team_boards()``, ``set_team_boards()`` for tests)
- ``settings`` ``MiroSettings``: the token (secret ``miro_access_token``), template board, limits

The state of each team's board lives in ``pathcreators.domain.boards``. Tests and the local
stack use the fake Miro in ``backend/tests/fakes/miro``; nothing here is ever pointed at real
Miro outside go-live (G-21).
"""

from pathcreators.integrations.miro.boards import BoardLinks, TeamBoards, TeamRef, embed_url
from pathcreators.integrations.miro.client import MiroBoard, MiroClient, MiroFrame
from pathcreators.integrations.miro.errors import (
    MiroAuthError,
    MiroConfigError,
    MiroError,
    MiroForbiddenError,
    MiroNotConfiguredError,
    MiroNotFoundError,
    MiroRateLimitError,
    MiroRequestError,
    MiroUnavailableError,
)
from pathcreators.integrations.miro.runtime import set_team_boards, team_boards
from pathcreators.integrations.miro.settings import MiroSettings

__all__ = [
    "BoardLinks",
    "MiroAuthError",
    "MiroBoard",
    "MiroClient",
    "MiroConfigError",
    "MiroError",
    "MiroForbiddenError",
    "MiroFrame",
    "MiroNotConfiguredError",
    "MiroNotFoundError",
    "MiroRateLimitError",
    "MiroRequestError",
    "MiroSettings",
    "MiroUnavailableError",
    "TeamBoards",
    "TeamRef",
    "embed_url",
    "set_team_boards",
    "team_boards",
]
