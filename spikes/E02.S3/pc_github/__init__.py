"""PathCreators' GitHub App client layer (ADR-004 spike; moves to the backend in E07.S2).

- ``settings``  the App's credentials, read from the secrets directory by file name
- ``client``    ``GitHubAppClient``: installation auth, usernames, repos, collaborators, secrets
- ``webhooks``  signature check and parsing of ``member`` / ``organization`` events
- ``receiver``  a FastAPI router that receives the App's webhooks
- ``errors``    the errors the orchestrator acts on
"""

from pc_github.client import GitHubAppClient
from pc_github.errors import (
    CollaboratorLimitError,
    GitHubError,
    PermissionMissingError,
    RateLimitError,
    RepoNameTakenError,
)
from pc_github.settings import GitHubAppSettings

__all__ = [
    "CollaboratorLimitError",
    "GitHubAppClient",
    "GitHubAppSettings",
    "GitHubError",
    "PermissionMissingError",
    "RateLimitError",
    "RepoNameTakenError",
]
