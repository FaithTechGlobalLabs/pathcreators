"""Stand-ins for the event-manager runbook rehearsal (E15.S1, ADR-011).

Runs, in one process, everything outside PathCreators that a rehearsal needs:

* the fake GitHub (``tests.fakes.github``) **with** the starter template and the webhook
  pointing at the local API, so "Create repository" and invitations work end to end;
* two fake Anthropic upstreams (``tests.gateway.fakes.anthropic_upstream``), a primary and a
  fallback, each with a switch to make it fail (the gateway-outage drill);
* a fake Slack-compatible chat webhook that keeps what it is sent (the alerts drill).

Run it from ``backend/`` (it imports the backend's test fakes)::

    PYTHONPATH=. uv run python ../scripts/runbook/fakes.py --api-url http://127.0.0.1:59664 \\
        --github-port 59667 --upstream-ports 59669,59670 --chat-port 59671 \\
        --state-dir ../.run/runbook

Controls (all on 127.0.0.1)::

    curl -X POST http://127.0.0.1:59669/_fake/mode -d '{"mode": "error500"}'   # fail
    curl -X POST http://127.0.0.1:59669/_fake/mode -d '{"mode": "ok"}'         # recover
    curl http://127.0.0.1:59671/_fake/posts                                    # chat posts
    curl -X POST http://127.0.0.1:59667/_fake/users -d '{"login": "maya-builds"}'  # + token

A person accepts a GitHub invitation with the token ``/_fake/users`` returns, through the same
``PATCH /user/repository_invitations/{id}`` call GitHub's own page makes.

The upstream keys and the GitHub App secrets are generated for this run and written under
``--state-dir`` only (never ``.secrets/``). Binds 127.0.0.1 only. Ctrl-C or SIGTERM stops it.
"""

from __future__ import annotations

import argparse
import json
import secrets
import signal
import socket
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from tests.fakes.github.testing import running_fake_github, serving
from tests.gateway.fakes.anthropic_upstream import create_app as create_upstream

REPO_ROOT = Path(__file__).resolve().parents[2]
MODES = {"ok", "error500", "error429", "overloaded", "bad_key"}


def bound(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    return sock


FAILS = {"error500": 500, "error429": 429, "overloaded": 529}


def upstream_app(name: str, key: str) -> FastAPI:
    app = create_upstream(name, key)

    # The shared fake answers count_tokens whatever its mode, but the gateway's health probe
    # *is* a count_tokens call: a real outage fails it too, or the breaker closes again at once.
    @app.middleware("http")
    async def outage(request: Request, call_next: Any) -> Any:
        status = FAILS.get(app.state.fake.mode)
        if status and request.url.path == "/v1/messages/count_tokens":
            return JSONResponse(
                {"type": "error", "error": {"type": "api_error", "message": f"fake {name}: down"}},
                status,
            )
        return await call_next(request)

    @app.post("/_fake/mode")
    async def set_mode(request: Request) -> JSONResponse:
        mode = str((await request.json()).get("mode", "ok"))
        if mode not in MODES:
            return JSONResponse({"error": f"mode must be one of {sorted(MODES)}"}, 400)
        app.state.fake.mode = mode
        return JSONResponse({"name": name, "mode": mode})

    @app.get("/_fake/stats")
    async def stats() -> JSONResponse:
        state = app.state.fake
        return JSONResponse({"name": name, "mode": state.mode, "requests": len(state.requests)})

    return app


def chat_app(log: Path) -> FastAPI:
    app = FastAPI()
    posts: list[dict[str, Any]] = []

    @app.post("/hook")
    async def hook(request: Request) -> JSONResponse:
        body = await request.json()
        posts.append(body)
        with log.open("a") as fh:
            fh.write(json.dumps(body) + "\n")
        return JSONResponse({"ok": True})

    @app.get("/_fake/posts")
    async def list_posts() -> JSONResponse:
        return JSONResponse(posts)

    return app


def start_upstreams(names: list[str], ports: list[int], keys_dir: Path) -> list[Any]:
    contexts = []
    for name, port in zip(names, ports, strict=True):
        key_file = keys_dir / name
        if not key_file.exists():  # keep the key across restarts: it is stored upstream-side
            key_file.write_text(secrets.token_urlsafe(24))
            key_file.chmod(0o600)
        ctx = serving(upstream_app(name, key_file.read_text()), bound(port))
        ctx.__enter__()
        contexts.append(ctx)
    return contexts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api-url", required=True, help="the local API, for GitHub webhooks")
    parser.add_argument("--github-port", type=int, required=True)
    parser.add_argument("--upstream-ports", required=True, help="primary,fallback")
    parser.add_argument("--chat-port", type=int, required=True)
    parser.add_argument("--users", default="", help="GitHub usernames that exist")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument(
        "--upstreams-only",
        action="store_true",
        help="serve only the two upstreams (on --upstream-ports)",
    )
    args = parser.parse_args()

    state_dir: Path = args.state_dir.resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    secrets_dir = state_dir / "github-secrets"
    keys_dir = state_dir / "upstream-keys"
    keys_dir.mkdir(mode=0o700, exist_ok=True)
    ports = [int(p) for p in args.upstream_ports.split(",")]
    names = ["mock-primary", "mock-fallback"]

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    if args.upstreams_only:
        contexts = start_upstreams(names, ports, keys_dir)
        sys.stdout.write(f"upstreams only: {ports}\n")
        sys.stdout.flush()
        try:
            stop.wait()
        finally:
            for ctx in reversed(contexts):
                ctx.__exit__(None, None, None)
        return 0

    with running_fake_github(
        tempfile.mkdtemp(prefix="github-", dir=state_dir),
        org="faithtech-builds-rehearsal",
        port=args.github_port,
        webhook_url=f"{args.api_url}/api/github/webhook",
        template_dir=REPO_ROOT / "templates" / "team-repo",
    ) as gh:
        for login in filter(None, (u.strip() for u in args.users.split(","))):
            gh.add_user(login)
        gh.write_secrets(secrets_dir)

        contexts = start_upstreams(names, ports, keys_dir)
        chat = serving(chat_app(state_dir / "chat-posts.jsonl"), bound(args.chat_port))
        chat.__enter__()
        contexts.append(chat)
        listed = ", ".join(f"{n}=http://127.0.0.1:{p}" for n, p in zip(names, ports, strict=True))
        sys.stdout.write(
            f"fake GitHub {gh.api_url} org {gh.org}; App secrets in {secrets_dir}\n"
            f"upstreams {listed}"
            f" (keys in {keys_dir})\n"
            f"chat webhook http://127.0.0.1:{args.chat_port}/hook\n"
        )
        sys.stdout.flush()
        try:
            stop.wait()
        finally:
            for ctx in reversed(contexts):
                ctx.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
