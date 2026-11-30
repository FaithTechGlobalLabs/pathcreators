"""Licence guardrails (E10.S1.T4, DES-07, NFR-13, Mobbin terms cl. 3.2: no caching, mirroring
or archiving of Mobbin materials).

* Every search goes to Mobbin: no result or image is served from a cache, however soon the
  same search repeats.
* Nothing about a search outlives the request: not in the gateway's objects, not in the
  logs, not in the metering table (which has no column that could hold it). Only counts.
* The aggregate limit is configuration (``design_org_requests_per_minute``), enforced
  across teams (``limit_scenarios.the_workspace_limit_is_shared_by_every_team``, and in real
  Redis by ``tests/db/test_design_limits_redis.py``).
"""

from __future__ import annotations

import gc
import logging
import secrets
from typing import Any

import pytest
from sqlalchemy import BigInteger, DateTime, String, Uuid

from pathcreators.design_gateway.settings import DesignGatewaySettings
from pathcreators.gateway.metering.models import DesignUsage
from pathcreators.settings import get_settings
from tests.design_gateway.support import design_gateway, text_of


async def test_repeated_searches_always_reach_mobbin() -> None:
    async with design_gateway() as h:
        first = await h.call("search_screens", {"query": "checkout"})
        second = await h.call("search_screens", {"query": "checkout"})
        assert text_of(first) != text_of(second), "the remaining searches differ"
        searches = h.mobbin.state.searches()
        assert len(searches) == 2, "no result cache"
        images = [r for r in h.mobbin.state.requests if r["path"].startswith("/images/")]
        assert len(images) == 8, "no image cache: 4 per search, fetched each time"


def _reachable_strings(roots: list[Any], depth: int = 6) -> str:
    """Every string reachable from ``roots`` through attributes and containers."""
    seen: set[int] = set()
    found: list[str] = []

    def walk(obj: Any, level: int) -> None:
        if id(obj) in seen or level > depth:
            return
        seen.add(id(obj))
        if isinstance(obj, str | bytes):
            found.append(obj if isinstance(obj, str) else obj.decode(errors="ignore"))
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(k, level + 1)
                walk(v, level + 1)
        elif isinstance(obj, list | tuple | set | frozenset):
            for v in obj:
                walk(v, level + 1)
        elif hasattr(obj, "__dict__"):
            walk(vars(obj), level + 1)

    for root in roots:
        walk(root, 0)
    return "\n".join(found)


async def test_nothing_about_a_search_is_kept(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATHCREATORS_MOBBIN_API_URL", "http://fake-mobbin.invalid")
    get_settings.cache_clear()
    caplog.set_level(logging.DEBUG)
    marker = "zebra-" + secrets.token_hex(4)
    try:
        async with design_gateway() as h:
            # The platform keeps the HTTP client's request log at WARNING (E14.S6 R-38); turn
            # it back on here so the host-only rewrite of result URLs is still checked.
            caplog.set_level(logging.DEBUG, logger="httpx2")
            result = await h.call("search_screens", {"query": f"checkout {marker}"})
            assert not result.isError
            title = text_of(result).splitlines()[1].split(". ", 1)[1].split(" — ")[0]
            assert marker.capitalize() in title or marker in title.lower()
            result_id = h.mobbin.state.searches()[0]["body"]  # what Mobbin was asked
            assert marker in result_id["query"]
            del result
            gc.collect()
            kept = _reachable_strings([h.gateway, h.usage, h.limiter, h.quotas])
            assert marker not in kept.lower(), "the query or a result stayed in memory"
    finally:
        get_settings.cache_clear()
    captured = capsys.readouterr()
    logged = "\n".join(
        [captured.out, captured.err, caplog.text, *(r.getMessage() for r in caplog.records)]
    ).lower()
    assert "design_gateway.request" in logged, "the gateway's logs were captured"
    assert marker not in logged, "the query or a result reached a log line"
    assert "/images/screen-" not in logged, "result image URLs are logged by host only"
    assert "fake-mobbin.invalid/[result]" in logged


def test_the_metering_table_holds_counts_only() -> None:
    columns = {c.name: type(c.type) for c in DesignUsage.__table__.columns}
    assert columns == {
        "id": Uuid,
        "event_id": Uuid,
        "team_id": Uuid,
        "builder_id": Uuid,
        "tool": String,
        "requests": BigInteger,
        "failed": BigInteger,
        "refused": BigInteger,
        "results": BigInteger,
        "first_used_at": DateTime,
        "last_used_at": DateTime,
    }
    assert DesignUsage.__table__.c.tool.type.length == 32  # type: ignore[attr-defined]


def test_the_aggregate_limit_is_configuration() -> None:
    settings = DesignGatewaySettings()
    assert settings.design_org_requests_per_minute == 50, "headroom under Mobbin's 60 per 60 s"
    assert settings.design_team_requests_per_minute < settings.design_org_requests_per_minute
