"""Which Miro client this process uses.

Outbox subscribers have no request (and so no ``app.state``), so the client is a process-wide
value: ``team_boards()`` builds it from ``MiroSettings`` on first use and keeps it (it holds a
connection pool). Tests and the local demo put their own with ``set_team_boards(...)``, for
example a ``MiroClient`` whose transport is the fake Miro.

Without a token or template board ``team_boards()`` raises ``MiroNotConfiguredError``; callers
record that the team is waiting for a board instead of failing.
"""

from __future__ import annotations

from pathcreators.integrations.miro.boards import TeamBoards
from pathcreators.integrations.miro.client import MiroClient
from pathcreators.integrations.miro.errors import MiroConfigError, MiroNotConfiguredError
from pathcreators.integrations.miro.settings import MiroSettings
from pathcreators.settings import Environment, Settings, get_settings

DEV_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)

_current: TeamBoards | None = None


def check_miro_settings(settings: MiroSettings, environment: Environment) -> None:
    """Outside local and test: the API URL must use https (the token travels on it), and once
    the token is set the Miro team must be named, so a retry searches only our team's boards
    for the copy an earlier attempt made."""
    if environment in DEV_ENVIRONMENTS:
        return
    if not settings.miro_api_url.startswith("https://"):
        raise MiroConfigError(
            f"miro_api_url must use https in {environment.value}: the Miro token travels on it"
        )
    if settings.miro_access_token is not None and not (settings.miro_team_id or "").strip():
        raise MiroConfigError(
            f"Set PATHCREATORS_MIRO_TEAM_ID in {environment.value}: the Miro team that team "
            "boards are copied into"
        )


def build_team_boards(settings: MiroSettings, environment: Environment) -> TeamBoards:
    check_miro_settings(settings, environment)
    missing = settings.missing()
    if missing:
        raise MiroNotConfiguredError("Miro isn't set up on this server: " + ", ".join(missing))
    token = settings.miro_access_token.get_secret_value() if settings.miro_access_token else ""
    client = MiroClient(
        token=token.strip(),
        api_url=settings.miro_api_url,
        timeout=settings.miro_timeout_seconds,
        max_retries=settings.miro_max_retries,
        max_retry_wait=settings.miro_max_retry_wait_seconds,
    )
    return TeamBoards(client, settings)


def team_boards() -> TeamBoards:
    """The process's Miro team-board operations. Raises ``MiroNotConfiguredError``."""
    global _current
    if _current is None:
        core: Settings = get_settings()
        _current = build_team_boards(get_settings(MiroSettings), core.environment)
    return _current


def set_team_boards(boards: TeamBoards | None) -> None:
    """Use ``boards`` in this process (tests, the local demo); ``None`` goes back to settings."""
    global _current
    _current = boards


async def close_team_boards() -> None:
    global _current
    if _current is not None:
        await _current.client.aclose()
        _current = None
