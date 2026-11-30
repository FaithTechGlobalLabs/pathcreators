"""E14.S6 R-25 / R-28: a big or deeply nested body can't stall or crash a gateway replica.

The duplicate-key check (``proxy/body.py``) runs a Python hook for every JSON object, so a
body of millions of small objects took over a second to parse on the event loop, stalling
every stream on the replica. Big bodies are now parsed in a worker thread.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from pathcreators.gateway.proxy.body import (
    OFF_LOOP_BYTES,
    BodyAmbiguous,
    BodyNotJson,
    parse_object,
    parse_object_off_loop,
)
from tests.gateway.conftest import gateway


def _many_small_objects(size: int) -> bytes:
    item = b'{"a":1},'
    count = size // len(item)
    return b'{"model":"m","messages":[' + item * count + b'{"a":1}]}'


async def test_a_big_body_is_parsed_without_stalling_the_event_loop() -> None:
    raw = _many_small_objects(8 * 1024 * 1024)
    started = time.perf_counter()
    parse_object(raw)
    inline = time.perf_counter() - started  # how long the loop would have been blocked

    gaps: list[float] = []
    done = asyncio.Event()

    async def heartbeat() -> None:
        last = time.perf_counter()
        while not done.is_set():
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    beat = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.02)
    body = await parse_object_off_loop(raw)
    done.set()
    await beat
    assert body["model"] == "m"
    assert max(gaps) < inline / 3, f"the loop stalled {max(gaps):.2f}s (inline {inline:.2f}s)"


async def test_small_bodies_parse_on_the_loop_and_the_rules_are_the_same() -> None:
    assert await parse_object_off_loop(b'{"model":"m"}') == {"model": "m"}
    big_dup = b'{"model":"a","pad":"' + b"x" * OFF_LOOP_BYTES + b'","model":"b"}'
    with pytest.raises(BodyAmbiguous):
        await parse_object_off_loop(big_dup)
    with pytest.raises(BodyNotJson):
        await parse_object_off_loop(b"[" + b"1," * OFF_LOOP_BYTES + b"1]")


def test_deep_nesting_is_not_json_rather_than_a_crash() -> None:
    with pytest.raises(BodyNotJson):
        parse_object(b'{"a":' * 200_000 + b"1" + b"}" * 200_000)


async def test_the_gateway_answers_deep_nesting_with_400_not_500() -> None:
    async with gateway() as h:
        raw = b'{"model":"claude-sonnet-4-5","x":' + b"[" * 200_000 + b"]" * 200_000 + b"}"
        headers = {**h.auth(), "content-type": "application/json"}
        r = await h.client.post("/v1/messages", content=raw, headers=headers)
        assert r.status_code == 400
        assert r.json()["error"]["pathcreators_code"] == "invalid_json"
        assert h.usage.records[-1].outcome == "refused:invalid_json"
