"""Run the fake GitHub in-process (a uvicorn thread) for tests and demos.

    with running_fake_github(tmp_path, webhook_url=...) as gh:
        gh.api_url        # base URL for githubkit (…/api/v3)
        gh.root_url       # git clone URLs live here: f"{gh.root_url}/{owner}/{repo}.git"
        gh.state          # FakeGitHubState, for seeding and assertions
        gh.app_id, gh.private_key_pem, gh.webhook_secret   # the App's generated credentials

The App key pair and webhook secret are generated per run; nothing is read from disk.
"""

from __future__ import annotations

import os
import secrets
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.types import ASGIApp

from tests.fakes.github.gitstore import GitStore
from tests.fakes.github.hooks import Delivery, WebhookSender
from tests.fakes.github.server import create_app
from tests.fakes.github.state import FakeGitHubState, FakeJob, Fault, Limits, User
from tests.ports import bound_socket

# The permissions ADR-004 asks for. Tests run the client with exactly these.
APP_PERMISSIONS = {
    "administration": "write",
    "contents": "read",
    "metadata": "read",
    "secrets": "write",
    "actions_variables": "write",
    "packages": "read",
    "members": "read",
    # E10.S2: a failed deploy's jobs and log (GIT-09). GO-LIVE: add to the GitHub App.
    "actions": "read",
    # F-03: PC_KUBECONFIG is an environment secret of the main-only "live" environment.
    # GO-LIVE: add to the GitHub App.
    "environments": "write",
}
APP_EVENTS = ["member", "organization"]


@dataclass
class FakeGitHub:
    state: FakeGitHubState
    store: GitStore
    root_url: str
    app_id: int
    private_key_pem: str
    webhook_secret: str
    org: str
    installation_id: int
    sender: WebhookSender | None = None
    """The fake's webhook sender: every delivery it built (signed), sent or not."""
    app: ASGIApp | None = None
    """The fake's FastAPI app (``app.state.log_download_headers``: each job-log download's
    headers, E10.S2)."""

    @property
    def api_url(self) -> str:
        return f"{self.root_url}/api/v3"

    def control(self) -> httpx.Client:
        return httpx.Client(base_url=self.root_url, timeout=10)

    def add_user(self, login: str, *, name: str | None = None) -> User:
        """A person with a GitHub account (``type`` User)."""
        return self.state.add_user(login, name=name)

    def rename_user(self, login: str, new_login: str) -> User:
        """The person renames their account: new login, same id."""
        return self.state.rename_user(login, new_login)

    def fail_next(
        self,
        kind: Literal["primary", "secondary", "server_error", "forbidden", "unprocessable"],
        *,
        path_prefix: str = "",
        count: int = 1,
        retry_after: int = 1,
        method: str | None = None,
    ) -> None:
        """Answer the next ``count`` matching requests with a rate limit, a server error, or a
        refusal (403 "not accessible by integration", 422)."""
        self.state.faults.append(
            Fault(kind, path_prefix, method, remaining=count, retry_after=retry_after)
        )

    def add_run(
        self,
        repo: str,
        run_id: int,
        *,
        attempt: int = 1,
        jobs: list[FakeJob] | None = None,
        name: str = "deploy",
        conclusion: str | None = "failure",
        steps: list[tuple[str, str | None]] | None = None,
        log: str = "",
    ) -> list[FakeJob]:
        """Record an Actions run in the org's repository (one job unless ``jobs`` is given);
        returns its jobs with their ids."""
        r = self.state.get_repo(self.org, repo)
        made = jobs or [
            FakeJob(
                id=self.state.next_id(),
                run_id=run_id,
                attempt=attempt,
                name=name,
                conclusion=conclusion,
                steps=steps or [],
                log=log,
            )
        ]
        r.runs[(run_id, attempt)] = made
        return made

    def accept_transfer(self, repo_id: int) -> None:
        """The new owner accepts a transfer that waits for them."""
        self.state.accept_transfer(repo_id)

    def deliveries(self, event: str | None = None) -> list[Delivery]:
        """The webhook deliveries so far (newest last), for replaying into an app under test."""
        found = list(self.sender.deliveries) if self.sender else []
        return [d for d in found if event is None or d.event == event]

    def write_secrets(self, directory: Path) -> None:
        """Write the App's credentials as secret files, named as the platform reads them."""
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, value in (
            ("github_app_id", str(self.app_id)),
            ("github_app_private_key", self.private_key_pem),
            ("github_webhook_secret", self.webhook_secret),
        ):
            path = directory / name
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(value)


def generate_app_key() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


def seed(
    state: FakeGitHubState,
    store: GitStore,
    *,
    org: str,
    public_key_pem: str,
    webhook_url: str | None,
    webhook_secret: str,
    template_dir: Path | None,
    template_name: str = "pathcreators-template",
    permissions: dict[str, str] | None = None,
    app_id: int = 4242,
) -> int:
    """Org with an owner, the App registered and installed on the org, the template repo."""
    state.add_user("faithtech-admin", name="FaithTech admin")
    state.add_org(org, owners=["faithtech-admin"])
    state.register_app(
        app_id=app_id,
        public_key_pem=public_key_pem,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        permissions=permissions or APP_PERMISSIONS,
        events=APP_EVENTS,
    )
    inst = state.install_app(org)
    if template_dir is not None:
        repo = state.add_repo(
            org,
            template_name,
            private=True,
            is_template=True,
            description="PathCreators starter template",
        )
        store.init_bare(org, repo.name)
        store.import_directory(org, repo.name, template_dir, "PathCreators starter template")
    return inst.id


@contextmanager
def serving(app: ASGIApp, sock: socket.socket | None = None) -> Iterator[str]:
    """Serve an ASGI app on 127.0.0.1 in a thread, on ``sock`` (default: a free port the
    kernel picks); yields its base URL."""
    sock = sock or bound_socket()
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError(f"server on port {port} did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@contextmanager
def running_fake_github(
    workdir: Path,
    *,
    webhook_url: str | None = None,
    template_dir: Path | None = None,
    org: str = "faithtech-sandbox",
    limits: Limits | None = None,
    permissions: dict[str, str] | None = None,
    port: int | None = None,
    webhook_secret: str | None = None,
) -> Iterator[FakeGitHub]:
    sock = bound_socket(port or 0)  # port 0: a free one, held from here on
    root_url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    private_pem, public_pem = generate_app_key()
    webhook_secret = webhook_secret or secrets.token_hex(20)
    state = FakeGitHubState(limits)
    store = GitStore(Path(workdir) / "git")
    inst_id = seed(
        state,
        store,
        org=org,
        public_key_pem=public_pem,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        template_dir=template_dir,
        permissions=permissions,
        # A fresh App id per run: githubkit caches JWTs per App id in a process-wide cache,
        # so two fakes with the same id and different keys would see each other's tokens.
        app_id=100_000 + secrets.randbelow(900_000),
    )
    app = create_app(state, store, root_url)
    with serving(app, sock):
        app_id = state.app.id if state.app else 0
        yield FakeGitHub(
            state,
            store,
            root_url,
            app_id,
            private_pem,
            webhook_secret,
            org,
            inst_id,
            sender=app.state.sender,
            app=app,
        )
