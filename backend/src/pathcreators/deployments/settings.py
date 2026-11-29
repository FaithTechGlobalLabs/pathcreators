"""Deploy settings (env ``PATHCREATORS_DEPLOYMENTS_*``). See ``README.md``."""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings

GITHUB_ACTIONS_ISSUER = "https://token.actions.githubusercontent.com"


class DeploymentSettings(ModuleSettings):
    # --- the deploy-status callback (GitHub Actions OIDC, ADR-014) ---------------------------
    deployments_oidc_issuer: str = GITHUB_ACTIONS_ISSUER
    """Who signs the workflow's identity token. GitHub's own issuer; locally the fake token
    service in ``tests/fakes/actions``."""
    deployments_oidc_jwks_url: str | None = None
    """Where the issuer's signing keys are. Unset: ``<issuer>/.well-known/jwks``."""
    deployments_oidc_audience: str = "pathcreators-deploy"
    """The audience the template's workflow asks for (``deploy/report.sh``). A token for any
    other audience is refused."""
    deployments_oidc_keys_cache_seconds: float = 3600.0
    """How long the issuer's keys are trusted before they are fetched again. An unknown key id
    fetches them at once (at most every ``deployments_oidc_keys_min_refresh_seconds``)."""
    deployments_oidc_keys_min_refresh_seconds: float = 60.0
    deployments_oidc_timeout_seconds: float = 5.0
    deployments_oidc_keys_failure_backoff_seconds: float = 5.0
    """After a failed key fetch, wait this long before the next one, doubling on each failure up
    to ``deployments_oidc_keys_failure_backoff_max_seconds``."""
    deployments_oidc_keys_failure_backoff_max_seconds: float = 300.0
    deployments_branch: str = "main"
    """Only runs on this branch report deploys (GIT-07: a push to the default branch)."""
    deployments_workflow_path: str = ".github/workflows/deploy.yml"
    """Only this workflow file, on the deploy branch, may report (``job_workflow_ref``)."""
    deployments_events: list[str] = Field(default_factory=lambda: ["push", "workflow_dispatch"])
    """The run triggers that may report (``event_name``): a push, or **Run workflow**."""
    deployments_github_web_url: str = "https://github.com"
    """For the link to a run's log: ``<this>/<owner>/<repo>/actions/runs/<id>/attempts/<n>``."""
    deployments_stale_after_minutes: int = 20
    """A deploy that started this long ago and never reported its end is shown as stalled
    (the template's workflow stops after 10 minutes)."""
    deployments_recent_limit: int = 10
    """How many past deploys the team page lists."""

    # --- the team's web address (HOST-02, ADR-005 "URL and TLS") ---------------------------
    # The Gateway, the listener prefix, the apps domain and the allowed issuers are
    # TeamNamespaceSettings (the listeners policy is rendered from them).
    deployments_cluster_issuer: str = "letsencrypt"
    """The ClusterIssuer of the per-event wildcard certificates (``pathcreators-local-ca`` on
    local staging; Terraform's ``cluster_issuer`` output). Must be one of
    ``team_namespace_listener_issuers``."""
    deployments_listener_wait_seconds: float = 30.0
    """How long one attempt waits for the Gateway to accept and program the event's listener
    and the team's route. Not ready yet: the part retries (the certificate may still be
    being issued)."""
    deployments_apps_public_port: int | None = None
    """The port in team URLs when the Gateway isn't on 443 (local staging: 59023)."""
