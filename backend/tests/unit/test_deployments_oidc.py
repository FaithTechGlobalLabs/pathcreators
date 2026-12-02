"""The deploy-status callback's authentication: GitHub Actions OIDC tokens (ADR-014)."""

from __future__ import annotations

import time
from typing import Any

import jwt
import pytest

from pathcreators.deployments.oidc import KeysUnavailableError, RunTokenVerifier, TokenError
from pathcreators.deployments.settings import DeploymentSettings
from tests.fakes.actions import FakeActionsOidc, RunClaims

AUD = "pathcreators-deploy"
RUN = RunClaims(
    repository="faithtech-sandbox/bn1-lumen-0a", repository_id=42, sha="a" * 40, run_id=7
)


class Keys:
    def __init__(self, *fakes: FakeActionsOidc) -> None:
        self.fakes = list(fakes)
        self.calls = 0
        self.fail = False

    async def __call__(self) -> dict[str, Any]:
        self.calls += 1
        if self.fail:
            raise OSError("no route to host")
        return {"keys": [k for f in self.fakes for k in f.jwks()["keys"]]}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def fake() -> FakeActionsOidc:
    return FakeActionsOidc(port=1)  # never started: the keys are handed over directly


def verifier(
    fake: FakeActionsOidc, keys: Keys | None = None, clock: Clock | None = None
) -> RunTokenVerifier:
    settings = DeploymentSettings(deployments_oidc_issuer=fake.issuer)
    return RunTokenVerifier(settings, keys or Keys(fake), clock=clock or Clock())


async def test_a_token_from_the_run_names_its_repository_commit_and_run(
    fake: FakeActionsOidc,
) -> None:
    identity = await verifier(fake).verify(fake.sign(RUN, AUD))
    assert identity.repository_id == 42
    assert identity.repository == "faithtech-sandbox/bn1-lumen-0a"
    assert identity.repository_owner == "faithtech-sandbox"
    assert identity.sha == "a" * 40
    assert (identity.run_id, identity.run_attempt) == (7, 1)
    assert identity.actor == "octo-pcdemo-x9"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"aud": "someone-else"}, "another service"),
        ({"iss": "https://token.actions.example.org"}, "isn't valid"),
        ({"exp": int(time.time()) - 3600, "iat": int(time.time()) - 4000}, "expired"),
        ({"ref": "refs/heads/feature"}, "Only runs on the main branch"),
        (
            {"job_workflow_ref": f"{RUN.repository}/.github/workflows/other.yml@refs/heads/main"},
            "Only the .github/workflows/deploy.yml workflow",
        ),
        (
            {"job_workflow_ref": "elsewhere/x/.github/workflows/deploy.yml@refs/heads/main"},
            "Only the .github/workflows/deploy.yml workflow",
        ),
        ({"event_name": "pull_request"}, "Only a push or Run workflow"),
        ({"repository_id": None}, "isn't valid"),
    ],
)
async def test_tokens_that_arent_for_us_are_refused(
    fake: FakeActionsOidc, change: dict[str, Any], message: str
) -> None:
    extra = {k: v for k, v in change.items() if v is not None}
    token = fake.sign(RUN, change.get("aud", AUD), **{k: v for k, v in extra.items() if k != "aud"})
    if change.get("repository_id", "") is None:  # drop a required claim
        payload = jwt.decode(token, options={"verify_signature": False})
        del payload["repository_id"]
        token = jwt.encode(payload, fake._key, algorithm="RS256", headers={"kid": fake.kid})
    with pytest.raises(TokenError, match=message):
        await verifier(fake).verify(token)


async def test_forged_and_unsigned_tokens_are_refused(fake: FakeActionsOidc) -> None:
    v = verifier(fake)
    other = FakeActionsOidc(port=1, kid=fake.kid)  # same key id, different key
    with pytest.raises(TokenError):
        await v.verify(other.sign(RUN, AUD, issuer=fake.issuer))
    header, payload, _ = fake.sign(RUN, AUD).split(".")
    with pytest.raises(TokenError):
        await v.verify(f"{header}.{payload}.")
    unsigned = jwt.encode(
        {**RUN.claims(), "aud": AUD, "iss": fake.issuer}, key="", algorithm="none"
    )
    with pytest.raises(TokenError):
        await v.verify(unsigned)
    with pytest.raises(TokenError):
        await v.verify("not-a-token")


async def test_rotated_keys_are_fetched_once_and_unknown_ones_rate_limited(
    fake: FakeActionsOidc,
) -> None:
    keys, clock = Keys(fake), Clock()
    v = verifier(fake, keys, clock)
    await v.verify(fake.sign(RUN, AUD))
    await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 1  # cached
    rotated = FakeActionsOidc(port=1)
    keys.fakes.append(rotated)
    clock.now += 120
    await v.verify(rotated.sign(RUN, AUD, issuer=fake.issuer))
    assert keys.calls == 2  # an unknown key id fetched the keys again
    stranger = FakeActionsOidc(port=1)
    for _ in range(5):
        with pytest.raises(TokenError, match="key GitHub doesn't publish"):
            await v.verify(stranger.sign(RUN, AUD, issuer=fake.issuer))
    assert keys.calls == 2  # within the minimum refresh interval: no more fetches
    clock.now += 4000  # the cache has expired
    await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 3


async def test_a_dispatched_run_reports_and_the_token_id_is_returned(
    fake: FakeActionsOidc,
) -> None:
    dispatched = RunClaims(
        repository=RUN.repository,
        repository_id=42,
        sha="b" * 40,
        run_id=8,
        event_name="workflow_dispatch",
    )
    identity = await verifier(fake).verify(fake.sign(dispatched, AUD, jti="token-1"))
    assert identity.jti == "token-1"
    assert identity.expires_at.timestamp() > time.time()


async def test_failed_fetches_back_off_and_unknown_keys_dont_hammer_github(
    fake: FakeActionsOidc,
) -> None:
    keys, clock = Keys(fake), Clock()
    v = verifier(fake, keys, clock)
    keys.fail = True
    for _ in range(5):  # a burst while GitHub is down: one fetch, then back off
        with pytest.raises(KeysUnavailableError):
            await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 1
    clock.now += 6  # past the first back-off (5 s)
    with pytest.raises(KeysUnavailableError):
        await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 2
    clock.now += 6  # the back-off doubled to 10 s: still waiting
    with pytest.raises(KeysUnavailableError):
        await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 2
    clock.now += 5
    keys.fail = False
    await v.verify(fake.sign(RUN, AUD))
    assert keys.calls == 3
    # Forged key ids: at most one fetch per minimum refresh interval, however many arrive.
    stranger = FakeActionsOidc(port=1)
    clock.now += 61
    for _ in range(20):
        with pytest.raises(TokenError):
            await v.verify(stranger.sign(RUN, AUD, issuer=fake.issuer))
    assert keys.calls == 4
    clock.now += 61
    with pytest.raises(TokenError):
        await v.verify(stranger.sign(RUN, AUD, issuer=fake.issuer))
    assert keys.calls == 5


async def test_github_unreachable(fake: FakeActionsOidc) -> None:
    keys, clock = Keys(fake), Clock()
    v = verifier(fake, keys, clock)
    keys.fail = True
    with pytest.raises(KeysUnavailableError):
        await v.verify(fake.sign(RUN, AUD))
    keys.fail = False
    clock.now += 6  # after the back-off
    await v.verify(fake.sign(RUN, AUD))
    keys.fail = True
    clock.now += 4000
    await v.verify(fake.sign(RUN, AUD))  # keeps the keys it has while GitHub is away
