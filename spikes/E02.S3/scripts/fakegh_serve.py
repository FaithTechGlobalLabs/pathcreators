"""Run the fake GitHub and the orchestrator's webhook receiver for the scripted demo.

Writes the App's generated credentials as secret files, named as the platform reads them
(implementation-plan §6): <state-dir>/secrets/github_app_id, github_app_private_key,
github_webhook_secret. Runs until SIGTERM/SIGINT.
"""

from __future__ import annotations

import argparse
import os
import secrets
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fakegithub.testing import running_fake_github, serving
from pc_github.receiver import demo_app


def write_secret(d: Path, name: str, value: str) -> None:
    path = d / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--receiver-port", type=int, required=True)
    p.add_argument("--template", type=Path, required=True)
    p.add_argument("--state-dir", type=Path, required=True)
    p.add_argument("--org", default="faithtech-sandbox")
    args = p.parse_args()

    args.state_dir.mkdir(parents=True, exist_ok=True)
    secrets_dir = args.state_dir / "secrets"
    secrets_dir.mkdir(mode=0o700, exist_ok=True)
    webhook_secret = secrets.token_hex(20)
    app, _events = demo_app(webhook_secret)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    with (
        serving(app, args.receiver_port) as receiver_url,
        running_fake_github(
            args.state_dir,
            webhook_url=f"{receiver_url}/github/webhook",
            webhook_secret=webhook_secret,
            template_dir=args.template,
            org=args.org,
            port=args.port,
        ) as gh,
    ):
        write_secret(secrets_dir, "github_app_id", str(gh.app_id))
        write_secret(secrets_dir, "github_app_private_key", gh.private_key_pem)
        write_secret(secrets_dir, "github_webhook_secret", gh.webhook_secret)
        print(
            f"fake GitHub {gh.api_url} (org {gh.org}); receiver {receiver_url}/github/webhook",
            flush=True,
        )
        stop.wait()


if __name__ == "__main__":
    main()
