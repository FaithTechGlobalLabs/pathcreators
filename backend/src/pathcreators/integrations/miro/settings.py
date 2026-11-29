"""Miro settings (the settings extension point; see pathcreators.settings).

The token is a secret file, ``.secrets/miro_access_token`` (in clusters the ``pathcreators-app``
Secret): the access token of **PathCreators' own Miro app**, installed on the FaithTech Miro
team by its admin (ADR-007). The rest are environment variables, ``PATHCREATORS_<FIELD>``.

=============================================  ==================================================
Environment variable                           Meaning
=============================================  ==================================================
``PATHCREATORS_MIRO_API_URL``                  REST base URL (default ``https://api.miro.com``).
                                               Point it at the fake Miro
                                               (``python -m tests.fakes.miro``) locally
``PATHCREATORS_MIRO_TEMPLATE_BOARD_ID``        The board every team board is copied from: our own
                                               template board (go-live G-21)
``PATHCREATORS_MIRO_TEAM_ID``                  The Miro team copies land in, and the team retries
                                               search for an earlier copy in. Required in staging
                                               and production once the token is set
``PATHCREATORS_MIRO_MODE_ALLOWED``             ``board_only`` (default): every team gets its own
                                               board. ``board_or_frame``: admins may switch an
                                               event, before AI access opens, to one shared board
                                               with a frame per team, where **every team can see
                                               and edit every other team's frame** (ADR-007
                                               fallback; BRN-02 doesn't hold)
``PATHCREATORS_MIRO_BOARD_NAME_PREFIX``        Boards are named ``<prefix> — <team>``
                                               (default ``PathCreators``)
``PATHCREATORS_MIRO_TIMEOUT_SECONDS``          Per-request timeout (default 10)
``PATHCREATORS_MIRO_MAX_RETRIES``              Retries of one request on a rate limit, a server
                                               error or a dropped connection (default 2)
``PATHCREATORS_MIRO_MAX_RETRY_WAIT_SECONDS``   Wait for a rate limit only when Miro asks for at
                                               most this long; longer raises ``MiroRateLimitError``
                                               and the outbox retries the event later (default 5)
=============================================  ==================================================

Without a token or a template board the integration is **not set up**: approved teams are
recorded as waiting for a board (``not_configured``) and get one with
``python -m pathcreators.domain.boards sync`` once it is.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings

MIRO_API_URL = "https://api.miro.com"


class MiroSettings(ModuleSettings):
    miro_access_token: SecretStr | None = None
    """Secret file ``miro_access_token``: PathCreators' Miro app token (scope ``boards:write``)."""

    miro_api_url: str = MIRO_API_URL
    miro_template_board_id: str | None = None
    miro_team_id: str | None = None
    miro_mode_allowed: Literal["board_only", "board_or_frame"] = "board_only"
    miro_board_name_prefix: str = Field(default="PathCreators", min_length=1, max_length=30)
    miro_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    miro_max_retries: int = Field(default=2, ge=0, le=5)
    miro_max_retry_wait_seconds: float = Field(default=5.0, ge=0, le=30)

    @property
    def frame_mode_allowed(self) -> bool:
        return self.miro_mode_allowed == "board_or_frame"

    def missing(self) -> list[str]:
        """The settings still needed before boards can be created (names only)."""
        out = []
        if self.miro_access_token is None or not self.miro_access_token.get_secret_value().strip():
            out.append("the secret file miro_access_token")
        if not (self.miro_template_board_id or "").strip():
            out.append("PATHCREATORS_MIRO_TEMPLATE_BOARD_ID")
        return out
