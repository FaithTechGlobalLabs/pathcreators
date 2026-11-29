"""Serve the fake Miro for the local dev stack, so the API makes team boards as it would in Miro.

Run from ``backend/``::

    uv run python -m tests.fakes.miro --port 59411

It generates the app token for this run and writes it as the secret file ``miro_access_token``
into ``--secrets-dir`` (default ``<repo>/.run/fakemiro/secrets``, never ``.secrets/``), then
prints the environment the API needs. Runs until Ctrl-C or SIGTERM. Binds 127.0.0.1 only.
"""

from __future__ import annotations

import argparse
import os
import signal
import threading
from pathlib import Path

from tests.fakes.miro.testing import running_fake_miro

REPO_ROOT = Path(__file__).resolve().parents[4]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.fakes.miro", description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="port on 127.0.0.1")
    parser.add_argument(
        "--secrets-dir", type=Path, default=REPO_ROOT / ".run" / "fakemiro" / "secrets"
    )
    args = parser.parse_args()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with running_fake_miro(args.port) as fake:
        secrets_dir: Path = args.secrets_dir
        secrets_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(
            secrets_dir / "miro_access_token", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
        )
        with os.fdopen(fd, "w") as f:
            f.write(fake.token)
        print(  # noqa: T201 - this is a command-line tool
            f"Fake Miro on {fake.api_url}. Point the API at it with:\n"
            f"  export PATHCREATORS_MIRO_API_URL={fake.api_url}\n"
            f"  export PATHCREATORS_MIRO_TEMPLATE_BOARD_ID={fake.template.id}\n"
            f"  export PATHCREATORS_MIRO_TEAM_ID={fake.state.team_id}\n"
            f"  export PATHCREATORS_SECRETS_DIR={REPO_ROOT / '.secrets'}:{secrets_dir}\n"
            f"Boards: curl {fake.api_url}/_fake/boards",
            flush=True,
        )
        stop.wait()


if __name__ == "__main__":
    main()
