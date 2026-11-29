from __future__ import annotations

import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from fakegithub.state import Limits
from fakegithub.testing import FakeGitHub, running_fake_github, serving
from pc_github import GitHubAppClient, GitHubAppSettings
from pc_github.receiver import demo_app

SPIKE = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = SPIKE / "sample-app"


@dataclass
class Env:
    gh: FakeGitHub
    receiver_url: str
    events: list[dict]

    def settings(self) -> GitHubAppSettings:
        return GitHubAppSettings(
            app_id=self.gh.app_id,
            private_key=self.gh.private_key_pem,
            webhook_secret=self.gh.webhook_secret,
            org=self.gh.org,
            api_url=self.gh.api_url,
        )

    def client(self, **kw: object) -> GitHubAppClient:
        kw.setdefault("mutation_interval", 0)
        return GitHubAppClient(self.settings(), **kw)  # type: ignore[arg-type]

    def user(self, login: str) -> dict:
        return (
            self.gh.control()
            .post("/_fake/users", json={"login": login, "name": login.title()})
            .json()
        )

    def accept(self, user: dict, invitation_id: int) -> httpx.Response:
        return httpx.patch(
            f"{self.gh.api_url}/user/repository_invitations/{invitation_id}",
            headers={
                "Authorization": f"token {user['token']}",
                "Accept": "application/vnd.github+json",
            },
        )

    def wait_events(self, n: int, timeout: float = 5) -> list[dict]:
        deadline = time.time() + timeout
        while len(self.events) < n and time.time() < deadline:
            time.sleep(0.02)
        return self.events


@contextmanager
def make_env(
    tmp_path: Path, limits: Limits | None = None, permissions: dict | None = None
) -> Iterator[Env]:
    secret = secrets.token_hex(20)
    app, events = demo_app(secret)
    with (
        serving(app) as receiver_url,
        running_fake_github(
            tmp_path,
            webhook_url=f"{receiver_url}/github/webhook",
            webhook_secret=secret,
            template_dir=TEMPLATE_DIR,
            limits=limits,
            permissions=permissions,
        ) as gh,
    ):
        yield Env(gh, receiver_url, events)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    with make_env(tmp_path) as e:
        yield e
