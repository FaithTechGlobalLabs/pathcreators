"""Serve the fake GitHub for the local dev stack, so the API talks to it as it would to GitHub.

Run from ``backend/``::

    uv run python -m tests.fakes.github --port 59330 --users octo-pcdemo-x9,maya-builds

It generates a GitHub App key pair and webhook secret for this run and writes them as secret
files named as the platform reads them (``github_app_id``, ``github_app_private_key``,
``github_webhook_secret``) into ``--secrets-dir`` (default ``<repo>/.run/fakegithub/secrets``,
never ``.secrets/``: those files would outlive the fake). It then prints the environment the API
needs to use it. Runs until Ctrl-C or SIGTERM. Binds 127.0.0.1 only.
"""

from __future__ import annotations

import argparse
import signal
import threading
from pathlib import Path

from tests.fakes.github.testing import running_fake_github

REPO_ROOT = Path(__file__).resolve().parents[4]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.fakes.github", description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="port on 127.0.0.1")
    parser.add_argument("--org", default="faithtech-sandbox", help="org the App is installed on")
    parser.add_argument(
        "--users",
        default="octo-pcdemo-x9",
        help="comma-separated GitHub usernames that exist (more: POST /_fake/users)",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=REPO_ROOT / ".run" / "fakegithub",
        help="where git repositories and the generated secrets go",
    )
    parser.add_argument("--secrets-dir", type=Path, default=None)
    args = parser.parse_args()

    state_dir: Path = args.state_dir
    secrets_dir: Path = args.secrets_dir or state_dir / "secrets"
    state_dir.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with running_fake_github(state_dir, org=args.org, port=args.port) as gh:
        for login in filter(None, (u.strip() for u in args.users.split(","))):
            gh.add_user(login)
        gh.write_secrets(secrets_dir)
        print(  # noqa: T201 - this is a command-line tool
            f"Fake GitHub on {gh.api_url} (org {gh.org}). Point the API at it with:\n"
            f"  export PATHCREATORS_GITHUB_API_URL={gh.api_url}\n"
            f"  export PATHCREATORS_GITHUB_ORG={gh.org}\n"
            f"  export PATHCREATORS_SECRETS_DIR={REPO_ROOT / '.secrets'}:{secrets_dir}\n"
            f'Add a person: curl -X POST {gh.root_url}/_fake/users -d \'{{"login": "name"}}\'\n'
            f"Rename one:   curl -X POST {gh.root_url}/_fake/users/name/rename "
            '-d \'{"new_login": "new-name"}\'',
            flush=True,
        )
        stop.wait()


if __name__ == "__main__":
    main()
