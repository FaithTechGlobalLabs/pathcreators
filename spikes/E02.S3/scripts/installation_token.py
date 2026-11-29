"""Print an installation token for the fake GitHub's App (what actions/checkout's token is to a run).

Usage: installation_token.py SECRETS_DIR API_URL ORG   (the token goes to stdout only)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from githubkit import AppAuthStrategy, GitHub

from pc_github.settings import GitHubAppSettings


async def main() -> None:
    secrets_dir, api_url, org = sys.argv[1:4]
    s = GitHubAppSettings.from_secrets_dir(secrets_dir, org=org, api_url=api_url)
    app = GitHub(AppAuthStrategy(str(s.app_id), s.private_key), base_url=api_url.rstrip("/") + "/")
    inst = (await app.rest.apps.async_get_org_installation(org)).parsed_data
    tok = (await app.rest.apps.async_create_installation_access_token(inst.id)).parsed_data
    sys.stdout.write(tok.token)


asyncio.run(main())
