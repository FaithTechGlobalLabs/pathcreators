"""The Mobbin client against the fake Mobbin (E10.S1.T2, ADR-003, DES-01).

The real client is the code path that runs with a key; here it talks to the fake REST API
(in process) with a key generated per run. Never the real Mobbin.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from pathcreators.integrations.mobbin import (
    AuthRejectedError,
    FakeMobbinClient,
    MobbinConfigError,
    MobbinError,
    MobbinSettings,
    NotConfiguredError,
    RateLimitedError,
    RealMobbinClient,
    UnconfiguredMobbinClient,
    UpstreamError,
    make_client,
)
from pathcreators.integrations.mobbin.client import host_allowed, parse_retry_after
from pathcreators.settings import Environment
from tests.fakes.mobbin.server import fingerprint
from tests.fakes.mobbin.testing import FakeMobbin, running_fake_mobbin


async def test_screens_are_searched_with_the_workspace_key() -> None:
    fake = FakeMobbin.create()
    client = fake.client()
    results = await client.search("screen", "checkout", platform="web", limit=3)
    assert len(results) == 3
    assert all(r.kind == "screen" and r.platform == "web" for r in results)
    assert results[0].title == "Checkout screen 1"
    assert results[0].app == "Lumen Pay"
    assert results[0].image_url.startswith(f"{fake.api_url}/images/")
    assert results[0].url_expires_at == "2099-01-01T00:00:00Z"
    assert results[0].link
    assert results[0].link.startswith("https://mobbin.com/screens/")
    (seen,) = fake.state.searches()
    assert seen["path"] == "/v1/screens/search"
    assert seen["key_sha256"] == fingerprint(fake.key)
    assert seen["body"] == {"query": "checkout", "platform": "web", "limit": 3}


async def test_flows_carry_their_screen_count_and_a_preview() -> None:
    fake = FakeMobbin.create()
    results = await fake.client().search("flow", "onboarding", platform="ios", limit=2)
    assert [r.kind for r in results] == ["flow", "flow"]
    assert results[0].screens == 3
    assert results[1].screens == 4
    assert results[0].image_url.endswith(".png")
    assert fake.state.searches()[0]["path"] == "/v1/flows/search"


async def test_the_limit_is_capped() -> None:
    fake = FakeMobbin.create()
    await fake.client().search("screen", "x", platform="web", limit=500)
    assert fake.state.searches()[0]["body"]["limit"] == 24


@pytest.mark.parametrize(
    ("mode", "error", "text"),
    [
        ("bad_key", AuthRejectedError, "HTTP 401"),
        ("no_plan", AuthRejectedError, "HTTP 403"),
        ("rate_limited", RateLimitedError, "retry after 7s"),
        ("error500", UpstreamError, "HTTP 500"),
        ("garbage", UpstreamError, "unexpected response shape"),
    ],
)
async def test_failures_are_distinct_and_never_carry_the_key(
    mode: str, error: type[Exception], text: str
) -> None:
    fake = FakeMobbin.create()
    fake.state.mode = mode
    with pytest.raises(error) as caught:
        await fake.client().search("screen", "checkout", platform="web", limit=3)
    assert text in str(caught.value)
    assert fake.key not in repr(caught.value)
    chained = caught.value.__context__ is not None and not caught.value.__suppress_context__
    assert caught.value.__cause__ is None, "no chain holding the request"
    assert not chained, "no chain holding the request"
    if mode == "rate_limited":
        assert isinstance(caught.value, RateLimitedError)
        assert caught.value.retry_after == 7


async def test_a_wrong_key_is_rejected() -> None:
    fake = FakeMobbin.create()
    with pytest.raises(AuthRejectedError):
        await fake.client(key="mobbin-wrong").search("screen", "x", platform="web", limit=1)


async def test_network_failures_are_upstream_errors() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(boom))
    client = RealMobbinClient("mobbin-k", http=http, api_url="http://x.invalid")
    with pytest.raises(UpstreamError) as caught:
        await client.search("screen", "x", platform="web", limit=1)
    assert caught.value.reason == "connect"
    assert "mobbin-k" not in repr(client)


async def test_images_are_fetched_without_the_key_and_size_capped() -> None:
    fake = FakeMobbin.create()
    client = fake.client()
    (result,) = await client.search("screen", "checkout", platform="web", limit=1)
    image = await client.image(result.image_url)
    assert image is not None
    assert image.mime_type == "image/png"
    assert image.data.startswith(b"\x89PNG")
    fetched = fake.state.requests[-1]
    assert fetched["path"].startswith("/images/")
    assert fetched["key_sha256"] is None
    tiny = RealMobbinClient(fake.key, http=fake.http(), api_url=fake.api_url, image_max_bytes=100)
    assert await tiny.image(result.image_url) is None, "too big: linked, not shown"


async def test_images_only_come_from_allowed_hosts() -> None:
    api = "https://api.mobbin.com"
    assert host_allowed("https://img.mobbin.com/a.png", ["mobbin.com"], api)
    assert host_allowed("https://mobbin.com/a.png", ["mobbin.com"], api)
    assert host_allowed("https://api.mobbin.com/a.png", [], api)
    assert not host_allowed("http://img.mobbin.com/a.png", ["mobbin.com"], api), "https only"
    assert not host_allowed("https://evilmobbin.com/a.png", ["mobbin.com"], api)
    assert not host_allowed("https://169.254.169.254/latest", ["mobbin.com"], api)
    assert not host_allowed("https://user:pw@img.mobbin.com/a", ["mobbin.com"], api)
    assert not host_allowed("file:///etc/passwd", ["mobbin.com"], api)
    local = "http://127.0.0.1:5000"
    assert host_allowed("http://127.0.0.1:5000/images/a.png", [], local), "the local fake"
    assert not host_allowed("http://127.0.0.1:6000/images/a.png", [], local)

    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"x", headers={"content-type": "image/png"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    client = RealMobbinClient("k", http=http, api_url=api)
    assert await client.image("https://169.254.169.254/latest/meta-data") is None
    assert seen == [], "a disallowed image is never requested"
    assert await client.image("https://img.mobbin.com/a.png") is not None


async def test_a_non_image_answer_is_not_shown() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(html))
    client = RealMobbinClient("k", http=http, api_url="https://api.mobbin.com")
    assert await client.image("https://img.mobbin.com/a.png") is None


def test_parse_retry_after() -> None:
    assert parse_retry_after("30") == 30
    assert parse_retry_after(None) is None
    assert parse_retry_after("soon") is None


def _settings(**values: Any) -> MobbinSettings:
    return MobbinSettings(**values)


def test_make_client_picks_by_key_mode_and_environment() -> None:
    http = httpx.AsyncClient()
    key = SecretStr("mobbin-test-key")
    real = make_client(_settings(mobbin_api_key=key), Environment.PRODUCTION, http)
    assert isinstance(real, RealMobbinClient)
    assert isinstance(make_client(_settings(), Environment.LOCAL, http), FakeMobbinClient)
    assert isinstance(make_client(_settings(), Environment.TEST, http), FakeMobbinClient)
    for env in (Environment.STAGING, Environment.PRODUCTION):
        assert isinstance(make_client(_settings(), env, http), UnconfiguredMobbinClient)
    unset = make_client(_settings(mobbin_mode="real"), Environment.LOCAL, http)
    assert isinstance(unset, UnconfiguredMobbinClient), "real mode never falls back to the fake"
    blank = make_client(_settings(mobbin_api_key=SecretStr("  \n")), Environment.STAGING, http)
    assert isinstance(blank, UnconfiguredMobbinClient)
    forced = make_client(_settings(mobbin_mode="fake", mobbin_api_key=key), Environment.LOCAL, http)
    assert isinstance(forced, FakeMobbinClient)
    for env in (Environment.STAGING, Environment.PRODUCTION):
        with pytest.raises(MobbinConfigError, match="only allowed locally and in tests"):
            make_client(_settings(mobbin_mode="fake"), env, http)


async def test_unconfigured_says_so() -> None:
    with pytest.raises(NotConfiguredError, match="not set up"):
        await UnconfiguredMobbinClient().search("screen", "x", platform="web", limit=1)


async def test_the_built_in_fake_is_deterministic_and_has_images() -> None:
    fake = FakeMobbinClient()
    one = await fake.search("screen", "checkout", platform="web", limit=3)
    two = await fake.search("screen", "checkout", platform="web", limit=3)
    assert one == two
    assert len(one) == 3
    image = await fake.image(one[0].image_url)
    assert image is not None
    assert image.data.startswith(b"\x89PNG")
    assert await fake.image("https://elsewhere.example/a.png") is None


@pytest.mark.parametrize("mode", ["error500", "rate_limited", "bad_key", "no_plan"])
async def test_the_key_never_reaches_logs_over_real_http(
    mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Real sockets, real HTTP client logging at DEBUG, a fake that echoes the Authorization
    header back in its error body: the key appears nowhere."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="httpx2")  # the platform keeps it at WARNING (R-38)
    with running_fake_mobbin() as fake:
        fake.state.mode = mode
        async with httpx.AsyncClient(timeout=10) as http:
            client = RealMobbinClient(fake.key, http=http, api_url=fake.api_url)
            with pytest.raises(MobbinError) as caught:
                await client.search("screen", "checkout", platform="web", limit=2)
    logged = "\n".join([caplog.text, *(r.getMessage() for r in caplog.records)])
    assert "POST http://127.0.0.1" in logged, "the client's logs were captured"
    assert fake.key not in logged
    assert fake.key not in repr(caught.value)
    assert fake.key not in json.dumps(str(caught.value))
