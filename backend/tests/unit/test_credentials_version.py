"""A rotated credential reloads the gateways without the store knowing about them (E12.S4).

The store increments its own Redis counter (``security/credentials/notify.py``); the gateways'
``RedisRoutingVersion`` reads it together with the routing version, so either moving reloads
the pool (and with it the opened credentials).
"""

from __future__ import annotations

from typing import Any

from pathcreators.gateway.providers.routing import VERSION_KEY, RedisRoutingVersion
from pathcreators.security.credentials.notify import CREDENTIALS_VERSION_KEY


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}

    async def mget(self, keys: list[str]) -> list[Any]:
        return [str(self.values[k]).encode() if k in self.values else None for k in keys]

    async def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]


async def test_the_routing_version_moves_when_a_credential_changes() -> None:
    redis = FakeRedis()
    version = RedisRoutingVersion(redis)  # type: ignore[arg-type]
    first = await version.current()
    await redis.incr(CREDENTIALS_VERSION_KEY)  # what credentials_changed() does
    second = await version.current()
    assert second != first
    await version.bump()  # an upstream or policy change
    assert await version.current() not in (first, second)
    assert redis.values == {CREDENTIALS_VERSION_KEY: 1, VERSION_KEY: 1}


def test_the_credential_store_does_not_import_the_gateway() -> None:
    import ast
    from pathlib import Path

    import pathcreators.security.credentials as package

    for path in Path(package.__file__).parent.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            assert not any(n.startswith("pathcreators.gateway") for n in names), path.name
