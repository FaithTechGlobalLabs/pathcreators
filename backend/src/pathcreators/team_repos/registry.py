"""How a team's namespace pulls its own image (ADR-005 registry decision; E07.S2).

Workflows push to the team repository's own GHCR package with the run's ``GITHUB_TOKEN``, so
no push credential is stored anywhere. The cluster pulls with a read-only ``ghcr-pull`` Secret
(``kubernetes.io/dockerconfigjson``) in the team's namespace, which the template's Deployment
and the namespace's ``default`` ServiceAccount reference.

``PullCredentials`` hands out that credential:

* ``GitHubAppPullCredentials``: a GitHub App installation token limited to the team's one
  repository with ``packages: read``. It lasts an hour, so the renewal job rewrites the Secret
  well before then. **Confirm at go-live** that GHCR accepts installation tokens for pulls of a
  repository-linked private package. If it doesn't, the fallback is a fine-grained token per
  event (``read:packages`` on the builds org) behind this same interface.
* ``NoPullCredentials``: a registry without login (the k3d stand-in). No Secret is written; a
  referenced but missing pull Secret only makes the kubelet log a warning.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pathcreators.integrations.github import GitHubClient
from pathcreators.integrations.kubernetes import MANAGED_BY, MANAGED_BY_LABEL, Manifest
from pathcreators.team_repos.settings import TeamRepoSettings

PULL_SECRET_NAME = "ghcr-pull"  # noqa: S105  (the Secret's name, not a value)
GHCR = "ghcr.io"


@dataclass(frozen=True)
class PullCredential:
    registry: str
    username: str
    password: str
    expires_at: datetime | None

    def __repr__(self) -> str:  # never the password
        return f"PullCredential(registry={self.registry!r}, expires_at={self.expires_at!r})"


class PullCredentials(Protocol):
    async def for_repo(self, repo: str) -> PullCredential | None:
        """A read-only credential for this repository's image, or None if none is needed."""
        ...


class GitHubAppPullCredentials:
    def __init__(self, github: GitHubClient) -> None:
        self.github = github

    async def for_repo(self, repo: str) -> PullCredential | None:
        scoped = await self.github.repo_token(repo, {"packages": "read"})
        return PullCredential(GHCR, "x-access-token", scoped.token, scoped.expires_at)


class NoPullCredentials:
    async def for_repo(self, repo: str) -> PullCredential | None:
        return None


def pull_credentials(settings: TeamRepoSettings, github: GitHubClient) -> PullCredentials:
    mode = settings.team_repo_pull_credentials
    if mode == "auto":
        host = settings.team_repo_image_registry.split("/", 1)[0]
        mode = "github-app" if host == GHCR else "none"
    return GitHubAppPullCredentials(github) if mode == "github-app" else NoPullCredentials()


def pull_secret(namespace: str, credential: PullCredential) -> Manifest:
    """The ``ghcr-pull`` Secret. Never logged."""
    auth = base64.b64encode(f"{credential.username}:{credential.password}".encode()).decode()
    config = {
        "auths": {
            credential.registry: {
                "username": credential.username,
                "password": credential.password,
                "auth": auth,
            }
        }
    }
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "kubernetes.io/dockerconfigjson",
        "metadata": {
            "name": PULL_SECRET_NAME,
            "namespace": namespace,
            "labels": {MANAGED_BY_LABEL: MANAGED_BY},
        },
        "data": {".dockerconfigjson": base64.b64encode(json.dumps(config).encode()).decode()},
    }
