"""GitHub settings (the settings extension point; see pathcreators.settings).

Secrets are files named after the field (``.secrets/github_app_id``, ``github_app_private_key``,
``github_webhook_secret``; in clusters the ``pathcreators-app`` Secret). The rest are
environment variables, ``PATHCREATORS_<FIELD>`` upper-cased.

===========================================  ====================================================
Environment variable                         Meaning
===========================================  ====================================================
``PATHCREATORS_GITHUB_MODE``                 ``auto`` (default): the App when its credentials
                                             exist; otherwise the in-memory fake locally and in
                                             tests, and "not set up" in staging and production.
                                             ``app`` insists on the App. ``fake`` is the
                                             in-memory directory (local and test only).
``PATHCREATORS_GITHUB_API_URL``              REST base URL. GitHub's by default; point it at the
                                             fake GitHub (``python -m tests.fakes.github``) to
                                             run the real client locally
``PATHCREATORS_GITHUB_ORG``                  The org the App is installed on (team repos live
                                             there, ADR-004). Required in ``app`` mode
``PATHCREATORS_GITHUB_TEMPLATE_REPO``        The starter template repository in the org
                                             (``templates/team-repo``, "Template repository"
                                             ticked). Default ``pathcreators-template``
``PATHCREATORS_GITHUB_ENVIRONMENTS``         Where team repos keep ``PC_KUBECONFIG`` (F-03).
                                             ``off`` (default, matching ADR-004's GitHub Free
                                             org): a repository-wide Actions secret, replaced
                                             whenever someone leaves; any branch's workflow can
                                             read it. ``required``: a secret of the main-only
                                             ``live`` environment (needs GitHub Team or
                                             Enterprise and the App's Environments permission);
                                             if GitHub refuses, the repository part fails with
                                             a setup error instead of falling back
``PATHCREATORS_GITHUB_FAKE_USERS``           Fake mode: comma-separated usernames that exist
``PATHCREATORS_GITHUB_TIMEOUT_SECONDS``      Per-request timeout (default 10)
``PATHCREATORS_GITHUB_MAX_RATE_LIMIT_WAIT_SECONDS``
                                             Wait and retry once when GitHub asks for at most
                                             this long; longer raises ``RateLimitError``
                                             (default 2, so a person isn't kept waiting)
===========================================  ====================================================
"""

from __future__ import annotations

from typing import Literal

from pydantic import SecretStr

from pathcreators.settings import ModuleSettings

GITHUB_API_URL = "https://api.github.com"


class GitHubSettings(ModuleSettings):
    github_app_id: str | None = None
    """Secret file ``github_app_id``: the App's numeric id."""
    github_app_private_key: SecretStr | None = None
    """Secret file ``github_app_private_key``: the App's private key, PEM."""
    github_webhook_secret: SecretStr | None = None
    """Secret file ``github_webhook_secret``: verifies webhook deliveries (used from E07.S2)."""

    github_mode: Literal["auto", "app", "fake"] = "auto"
    github_api_url: str = GITHUB_API_URL
    github_org: str | None = None
    github_template_repo: str = "pathcreators-template"
    github_environments: Literal["required", "off"] = "off"
    """Main-only deploy environment for ``PC_KUBECONFIG``: decided by this setting, never
    guessed from GitHub's answers (see the table above)."""
    github_fake_users: str = "octo-pcdemo-x9"
    github_timeout_seconds: float = 10.0
    github_max_rate_limit_wait_seconds: float = 2.0

    @property
    def has_app_credentials(self) -> bool:
        return bool(self.github_app_id and self.github_app_private_key)

    def fake_usernames(self) -> list[str]:
        return [u.strip() for u in self.github_fake_users.split(",") if u.strip()]
