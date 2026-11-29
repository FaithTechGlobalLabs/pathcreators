"""Serve the fake Mobbin, so a local gateway runs its real Mobbin client end to end.

Run from ``backend/``::

    uv run python -m tests.fakes.mobbin --port 59981

It generates the workspace key for this run and writes it as the secret file
``mobbin_api_key`` into ``--secrets-dir`` (default ``<repo>/.run/fakemobbin/secrets``, never
``.secrets/``), then prints the environment the gateway needs. Runs until Ctrl-C or SIGTERM.
Binds 127.0.0.1 only. ``--log`` appends each request (credential fingerprinted) as JSONL.
"""

from __future__ import annotations

import argparse
import os
import signal
import threading
from pathlib import Path

from tests.fakes.mobbin.testing import running_fake_mobbin

REPO_ROOT = Path(__file__).resolve().parents[4]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.fakes.mobbin", description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="port on 127.0.0.1")
    parser.add_argument(
        "--secrets-dir", type=Path, default=REPO_ROOT / ".run" / "fakemobbin" / "secrets"
    )
    parser.add_argument("--log", type=Path, default=None)
    args = parser.parse_args()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with running_fake_mobbin(args.port, log=args.log) as fake:
        secrets_dir: Path = args.secrets_dir
        secrets_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(secrets_dir / "mobbin_api_key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(fake.key)
        print(  # noqa: T201 - this is a command-line tool
            f"Fake Mobbin on {fake.api_url}. Point the gateway at it with:\n"
            f"  export PATHCREATORS_MOBBIN_API_URL={fake.api_url}\n"
            f"  export PATHCREATORS_MOBBIN_MODE=real\n"
            f"  export PATHCREATORS_SECRETS_DIR={REPO_ROOT / '.secrets'}:{secrets_dir}\n"
            f"Requests: curl {fake.api_url}/_fake/requests",
            flush=True,
        )
        stop.wait()


if __name__ == "__main__":
    main()
