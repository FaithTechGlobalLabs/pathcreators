"""Team repository settings (env ``PATHCREATORS_TEAM_REPO_*``). See ``README.md``."""

from __future__ import annotations

from typing import Literal

from pathcreators.settings import ModuleSettings


class TeamRepoSettings(ModuleSettings):
    team_repo_image_registry: str = "ghcr.io/{org}"
    """Where a team's workflow pushes its image; the image is ``<this>/<repo name>``. ``{org}``
    is the GitHub org in lower case. Default: GitHub's container registry, pushed with the
    run's own ``GITHUB_TOKEN`` (ADR-005 registry decision). Locally: the k3d registry as the
    runner reaches it (``127.0.0.1:59021/teams``)."""
    team_repo_image_pull_registry: str | None = None
    """The same registry as the cluster names it, if different (the k3d registry locally:
    ``k3d-pc-e01s2-registry:5000/teams``)."""
    team_repo_apps_domain: str = "apps.pathcreators.localtest.me"
    """Team apps live at ``<team>.<event>.<this>`` (ADR-005); set to ``apps.<zone>``. Only the
    fallback for ``PC_APP_HOST``: the ``web_address`` part claims the real hostname under
    ``team_namespace_apps_domain`` (keep both the same)."""
    team_repo_api_url: str | None = None
    """PathCreators' public address for ``PC_API_URL`` (where workflows report deploys, E07.S4).
    Unset: ``auth_public_base_url``, where people open the web app (the API is on the same
    host)."""
    team_repo_kubernetes_api_url: str | None = None
    """The Kubernetes API address GitHub's runners use in ``PC_KUBECONFIG``. Unset: the
    address the orchestrator itself uses (fine locally; in a cluster that is an internal
    address, so set the cluster's public endpoint)."""
    team_repo_deploy_token_hours: int = 72
    """Longest lifetime of one deploy token in ``PC_KUBECONFIG`` (ADR-005). Never past the
    event's end plus ``team_repo_credential_grace_hours``."""
    team_repo_credential_grace_hours: int = 24
    """Deploy and pull credentials are renewed until this long after the event ends."""
    team_repo_deploy_renew_before_hours: int = 24
    """Re-issue ``PC_KUBECONFIG`` when less than this remains."""
    team_repo_pull_credentials: Literal["auto", "github-app", "none"] = "auto"
    """How the namespace pulls the team's image. ``github-app``: a ``ghcr-pull`` Secret from an
    installation token limited to the team's repository with ``packages: read`` (confirm at
    go-live that GHCR accepts it). ``none``: the registry needs no login (the k3d stand-in).
    ``auto``: ``github-app`` when the image registry is ``ghcr.io``."""
    team_repo_pull_renew_before_minutes: int = 30
    """Rewrite the pull Secret when less than this remains (installation tokens last 1 h)."""
    team_repo_credential_check_interval_seconds: float = 600.0
    """How often to look for credentials to renew."""
    team_repo_populate_timeout_seconds: float = 60.0
    """How long to wait for GitHub's asynchronous template copy before retrying later."""
    team_repo_sync_interval_seconds: float = 60.0
    """How often to compare repository access with team membership (GIT-04: within 5 min)."""
    team_repo_poll_interval_seconds: float = 900.0
    """How often to re-check pending invitations, in case a webhook was missed (ADR-004)."""
    team_repo_resends_per_day: int = 3
    """"Resend invite" per member per 24 hours (resends count towards GitHub's 50 a day)."""
