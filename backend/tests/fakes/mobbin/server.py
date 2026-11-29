"""A fake Mobbin REST API: what the design gateway's ``RealMobbinClient`` calls.

It speaks the shape in docs.mobbin.com/api-reference (``POST /v1/screens/search``, Bearer
Workspace API key, 401/403/429) plus ``POST /v1/flows/search``, and serves small generated
images under ``/images/``. No network, no real data.

Faults for tests (``state.mode``): ``bad_key`` (401), ``no_plan`` (403), ``rate_limited`` (429
with ``Retry-After``), ``error500``, ``garbage`` (200 with an unreadable body).

Every request is recorded (``state.requests``) with the credential as a short SHA-256
fingerprint only, so tests can check which key arrived (and that images were fetched
without one) while nothing ever holds the key itself.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from pathcreators.integrations.mobbin.client import FAKE_APPS, solid_png


def fingerprint(value: str | None) -> str | None:
    return hashlib.sha256(value.encode()).hexdigest()[:16] if value else None


@dataclass
class FakeMobbinState:
    key: str = field(default_factory=lambda: "mobbin-fake-" + secrets.token_hex(16))
    base_url: str = "http://fake-mobbin.invalid"
    mode: str = "ok"
    retry_after: int = 7
    log: Path | None = None
    requests: list[dict[str, Any]] = field(default_factory=list)

    def record(self, entry: dict[str, Any]) -> None:
        self.requests.append(entry)
        if self.log is not None:
            with self.log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")

    def searches(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["path"].endswith("/search")]


def _err(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"message": message}}, status_code=status, headers=headers)


def _item(state: FakeMobbinState, kind: str, query: str, platform: str, i: int) -> dict[str, Any]:
    app = FAKE_APPS[i % len(FAKE_APPS)]
    rid = f"{kind}-{hashlib.sha256(f'{query}:{i}'.encode()).hexdigest()[:10]}"
    image = {
        "url": f"{state.base_url}/images/{rid}.png",
        "url_expires_at": "2099-01-01T00:00:00Z",
    }
    item: dict[str, Any] = {
        "id": rid,
        "title": f"{query.title()} {('screen', 'flow')[kind == 'flow']} {i + 1}",
        "app": {"name": app},
        "platform": platform,
        "url": f"https://mobbin.com/{kind}s/{rid}",
    }
    if kind == "flow":
        item["screens"] = [{"image": image} for _ in range(3 + i % 3)]
    else:
        item["image"] = image
    return item


def create_app(state: FakeMobbinState | None = None) -> FastAPI:
    app = FastAPI()
    app.state.fake = state = state or FakeMobbinState()

    async def search(kind: str, request: Request) -> Response:
        raw = await request.body()
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else None
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        state.record(
            {
                "ts": time.time(),
                "path": request.url.path,
                "key_sha256": fingerprint(token),
                "body": body,
            }
        )
        if token != state.key or state.mode == "bad_key":
            return _err(401, "invalid api key")
        if state.mode == "no_plan":
            return _err(403, "plan has no API access")
        if state.mode == "rate_limited":
            return _err(429, "rate limited", {"Retry-After": str(state.retry_after)})
        if state.mode == "error500":
            return _err(500, f"boom; echo={auth}")  # the worst case for a leak
        if state.mode == "garbage":
            return Response(b"<html>not json</html>", media_type="text/html")
        query = str(body.get("query", ""))
        platform = str(body.get("platform", "ios"))
        limit = max(1, min(int(body.get("limit", 10)), 100))
        items = [_item(state, kind, query, platform, i) for i in range(min(limit, 12))]
        return JSONResponse({f"{kind}s": items, "total": len(items)})

    @app.post("/v1/screens/search")
    async def screens(request: Request) -> Response:
        return await search("screen", request)

    @app.post("/v1/flows/search")
    async def flows(request: Request) -> Response:
        return await search("flow", request)

    @app.get("/images/{name}")
    async def image(name: str, request: Request) -> Response:
        state.record(
            {
                "ts": time.time(),
                "path": request.url.path,
                "key_sha256": fingerprint(request.headers.get("authorization")),
            }
        )
        digest = hashlib.sha256(name.encode()).digest()
        return Response(
            solid_png(32, 64, (digest[0], digest[1], digest[2])), media_type="image/png"
        )

    @app.get("/_fake/requests")
    async def seen() -> JSONResponse:
        return JSONResponse(state.requests)

    return app
