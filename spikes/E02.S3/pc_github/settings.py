"""The App's settings. Secrets are files named after the setting (implementation-plan §6)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SECRET_FILES = ("github_app_id", "github_app_private_key", "github_webhook_secret")


@dataclass(frozen=True)
class GitHubAppSettings:
    app_id: int
    private_key: str
    webhook_secret: str
    org: str
    api_url: str = "https://api.github.com"
    template: str = "pathcreators-template"  # template repo in ``org``

    def __repr__(self) -> str:  # never print the key or the secret
        return (
            f"GitHubAppSettings(app_id={self.app_id}, org={self.org!r}, "
            f"api_url={self.api_url!r}, template={self.template!r})"
        )

    @classmethod
    def from_secrets_dir(
        cls,
        secrets_dir: Path | str,
        *,
        org: str,
        api_url: str | None = None,
        template: str | None = None,
    ) -> GitHubAppSettings:
        d = Path(secrets_dir)
        missing = [name for name in SECRET_FILES if not (d / name).is_file()]
        if missing:
            raise FileNotFoundError(f"missing secret files in {d}: {', '.join(missing)}")
        return cls(
            app_id=int((d / "github_app_id").read_text().strip()),
            private_key=(d / "github_app_private_key").read_text(),
            webhook_secret=(d / "github_webhook_secret").read_text().strip(),
            org=org,
            api_url=api_url or os.environ.get("PC_GITHUB_API_URL", "https://api.github.com"),
            template=template or "pathcreators-template",
        )
