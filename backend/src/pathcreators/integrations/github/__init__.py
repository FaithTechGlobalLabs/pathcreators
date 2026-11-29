"""The FaithTech GitHub App (zone int-github, ADR-004), promoted from spike E02.S3.

* ``client``    the ``GitHubClient`` protocol, ``GitHubUser``, ``RepoRef``, and ``GitHubAppClient``
                (githubkit: App JWT, cached installation token, rate-limit handling,
                repositories, Actions secrets and variables, collaborators; archiving and
                transferring a repository after the event, E13.S2; a deploy run's jobs and the
                end of a job's log, E10.S2)
* ``webhooks``  the webhook signature check and the ``member``/``organization`` events
* ``memory``    ``InMemoryGitHubClient`` (fake mode) and ``UnconfiguredGitHubClient``
* ``runtime``   picking the client from settings; the FastAPI dependency ``GitHubDep``
* ``usernames`` what a username looks like, checked before GitHub is asked
* ``settings``  ``GitHubSettings``
* ``errors``    the errors callers act on

Tests and the local dev stack use the fake GitHub server in ``backend/tests/fakes/github``: the
real client, talking HTTP to a stand-in. Nothing here ever needs the real GitHub to be tested.

**Contract for callers that act on people's accounts (E07.S2 invitations):** a ``GitHubUser``
found *by login* says who holds that name now, not who a member is. Logins are renamed and
freed, and anyone can type anyone's name. Invite only ids the intake marks
``github_verified`` (see ``pathcreators/domain/intake/README.md``), and re-resolve them *by id*
(``get_user_by_id``) before acting. Nothing proves a member owns an account (no OAuth yet): a
GitHub invitation still has to be accepted by the account's owner.

**Running it.** One ``GitHubAppClient`` per process (``runtime.install_github_client``): it keeps
one connection pool and its own token cache; a 401 drops the cached installation and tokens and
retries once. Errors and logs carry the method and status, never the path (paths hold
usernames). Callers bound each lookup with their own deadline (the intake uses 5 seconds).
"""

from pathcreators.integrations.github.client import (
    GitHubAppClient,
    GitHubClient,
    GitHubUser,
    InviteResult,
    RepoInvitation,
    RepoRef,
    ScopedToken,
    WorkflowJob,
)
from pathcreators.integrations.github.errors import (
    CollaboratorLimitError,
    GitHubConfigError,
    GitHubError,
    GitHubUnavailableError,
    PermissionMissingError,
    RateLimitError,
    RepoNameTakenError,
    RepoTransferRefusedError,
)
from pathcreators.integrations.github.memory import (
    InMemoryGitHubClient,
    UnconfiguredGitHubClient,
    fake_user_id,
)
from pathcreators.integrations.github.runtime import (
    GitHubDep,
    build_github_client,
    check_github_settings,
    close_github_client,
    get_github_client,
    install_github_client,
)
from pathcreators.integrations.github.settings import GitHubSettings
from pathcreators.integrations.github.usernames import clean_username, is_valid_login

__all__ = [
    "CollaboratorLimitError",
    "GitHubAppClient",
    "GitHubClient",
    "GitHubConfigError",
    "GitHubDep",
    "GitHubError",
    "GitHubSettings",
    "GitHubUnavailableError",
    "GitHubUser",
    "InMemoryGitHubClient",
    "InviteResult",
    "PermissionMissingError",
    "RateLimitError",
    "RepoInvitation",
    "RepoNameTakenError",
    "RepoRef",
    "RepoTransferRefusedError",
    "ScopedToken",
    "UnconfiguredGitHubClient",
    "WorkflowJob",
    "build_github_client",
    "check_github_settings",
    "clean_username",
    "close_github_client",
    "fake_user_id",
    "get_github_client",
    "install_github_client",
    "is_valid_login",
]
