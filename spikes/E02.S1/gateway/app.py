"""PathCreators AI gateway spike: builder auth -> checks -> pool -> SSE passthrough.

Run:  PC_GATEWAY_CONFIG=config/mock-pool.yaml uvicorn gateway.app:app --host 127.0.0.1 --port 58610
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from gateway.adapters import UpstreamStreamError
from gateway.auth import MESSAGES, BuilderRegistry, GatewayDenied, Principal, extract_token
from gateway.config import GatewayConfig, load_config
from gateway.pool import DispatchResult, NoUpstreamAvailable, Pool
from gateway.sse import SSEParser, sse_event

log = logging.getLogger("gateway")
MAX_DISPATCH_ROUNDS = 3


def _stream_error(message: str) -> bytes:
    """The Messages API's own mid-stream error event. Claude Code treats
    overloaded_error as retryable, and the retry lands on a healthy upstream."""
    return sse_event("error", {"type": "error", "error": {"type": "overloaded_error", "message": message}})


def _usage_from_events(parser: SSEParser, chunk: bytes, usage: dict[str, int]) -> None:
    for ev in parser.feed(chunk):
        if ev.event == "message_start":
            u = ev.json()["message"].get("usage", {})
            usage["input_tokens"] = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        elif ev.event == "message_delta":
            u = ev.json().get("usage", {})
            usage["output_tokens"] = u.get("output_tokens", usage.get("output_tokens", 0))
            if u.get("input_tokens"):
                usage["input_tokens"] = max(usage.get("input_tokens", 0), u["input_tokens"])
        elif ev.event == "message_stop":
            usage["complete"] = 1


def create_app(cfg: GatewayConfig, client_factory: Any = None) -> FastAPI:
    """client_factory lets tests route upstream calls to in-process mock apps."""
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # noqa: ANN202
        client = client_factory() if client_factory else httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=10.0))
        state["client"] = client
        state["pool"] = Pool(cfg, client)
        app.state.pool = state["pool"]
        state["registry"] = BuilderRegistry(cfg.state_file, cfg.read_secret("builder_token_pepper"), cfg.denial_status)
        yield
        await client.aclose()

    app = FastAPI(title="PathCreators AI gateway spike", lifespan=lifespan)

    def record(entry: dict[str, Any]) -> None:
        """GW-05 / GW-10: metadata only, never prompt or response content."""
        log.info("usage %s", json.dumps(entry))
        if cfg.usage_log:
            cfg.usage_log.parent.mkdir(parents=True, exist_ok=True)
            with cfg.usage_log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")

    def deny(e: GatewayDenied, path: str, principal: Principal | None = None) -> JSONResponse:
        record({"ts": time.time(), "path": path, "outcome": e.code, "status": e.status, "builder": principal.builder_id if principal else None})
        return JSONResponse(e.body(), status_code=e.status, headers=e.headers())

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"ok": True}

    @app.get("/admin/pool")
    async def pool_status(request: Request) -> Any:
        if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient"):
            return JSONResponse({"error": "local only"}, status_code=403)
        return state["pool"].status()

    async def handle(request: Request, path: str) -> Response:
        registry: BuilderRegistry = state["registry"]
        pool: Pool = state["pool"]
        try:
            principal = registry.authorize(extract_token(request))
        except GatewayDenied as e:
            return deny(e, path)
        body = await request.json()
        requested = body.get("model", "")
        body["model"] = pool.resolve_model(requested)
        headers = {k.lower(): v for k, v in request.headers.items()}
        query = request.url.query  # e.g. Claude Code's ?beta=true, forwarded verbatim
        started = time.time()
        all_attempts: list[str] = []

        # Dispatch, and peek the first chunk so an upstream that accepts and then
        # dies before sending anything still fails over invisibly.
        result: DispatchResult | None = None
        first = b""
        body_iter: AsyncIterator[bytes] | None = None
        for _ in range(MAX_DISPATCH_ROUNDS):
            try:
                result = await pool.dispatch(path, body, headers, query)
            except NoUpstreamAvailable as e:
                all_attempts += [f"{a.upstream}:{a.outcome}" for a in e.attempts]
                result = None
                break
            all_attempts += [f"{a.upstream}:{a.outcome}" for a in result.attempts]
            body_iter = result.response.body.__aiter__()
            try:
                first = await body_iter.__anext__()
                break
            except StopAsyncIteration:
                first = b""
                break
            except httpx.HTTPError as e:
                pool.mark_failure(result.upstream.id, f"died before first byte: {type(e).__name__}")
                all_attempts.append(f"{result.upstream.id}:died-before-first-byte")
                await result.response.close()
                result = None
        if result is None or body_iter is None:
            record({"ts": started, "builder": principal.builder_id, "team": principal.team_id, "event": principal.event_id, "path": path,
                    "outcome": "no_upstream", "attempts": all_attempts})
            err = GatewayDenied(529, "overloaded_error", "no_upstream", MESSAGES["no_upstream"], retry=True)
            return JSONResponse(err.body(), status_code=529, headers=err.headers())

        up = result.upstream
        resp = result.response
        meta = {"ts": started, "builder": principal.builder_id, "team": principal.team_id, "event": principal.event_id, "path": path,
                "requested_model": requested, "served_model": resp.served_model, "upstream": up.id, "status": resp.status,
                "stream": bool(body.get("stream")), "attempts": all_attempts}

        if not body.get("stream") or resp.status >= 400 or path.endswith("count_tokens"):
            rest = b"".join([c async for c in body_iter])
            await resp.close()
            data = first + rest
            if resp.status < 400 and path.endswith("/messages"):
                try:
                    u = json.loads(data).get("usage", {})
                    tokens = u.get("input_tokens", 0) + u.get("output_tokens", 0)
                    registry.record_usage(principal.team_id, tokens)
                    meta.update(input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0))
                except ValueError:
                    pass
            if resp.status < 400:
                pool.mark_success(up.id)
            record(dict(meta, outcome="ok" if resp.status < 400 else "upstream_error", duration_s=round(time.time() - started, 3)))
            return Response(data, status_code=resp.status, headers=resp.headers, media_type=resp.headers.get("content-type", "application/json"))

        async def passthrough() -> AsyncIterator[bytes]:
            parser = SSEParser()
            usage: dict[str, int] = {}
            outcome = "ok"
            detail = ""
            try:
                _usage_from_events(parser, first, usage)
                yield first
                async for chunk in body_iter:
                    _usage_from_events(parser, chunk, usage)
                    yield chunk
                if not usage.get("complete"):
                    # The upstream closed the stream cleanly but never sent message_stop:
                    # the answer is incomplete, so don't let it pass as a success.
                    raise UpstreamStreamError("stream ended without message_stop")
            except (UpstreamStreamError, ValueError) as e:
                # Truncated or malformed stream (missing message_stop, bad JSON in an
                # upstream or translated event). Same handling as a dropped connection.
                outcome, detail = "truncated", str(e)
                pool.mark_failure(up.id, f"truncated: {e}")
                yield _stream_error("PathCreators: the AI provider sent an incomplete response; retrying.")
            except (httpx.HTTPError, RuntimeError) as e:
                # Upstream died mid-stream. Bytes already reached the builder, so we
                # can't replay elsewhere without duplicating output. End with the API's
                # own mid-stream error event; Claude Code retries / continues, and the
                # retry lands on the next healthy upstream.
                outcome = f"upstream_dropped_mid_stream:{type(e).__name__}"
                pool.mark_failure(up.id, outcome)
                yield _stream_error("PathCreators: the AI provider dropped the connection; retrying.")
            else:
                pool.mark_success(up.id)
            finally:
                await resp.close()
                tokens = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                registry.record_usage(principal.team_id, tokens)
                extra = {"detail": detail} if detail else {}
                record(dict(meta, outcome=outcome, **extra, input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
                            complete=bool(usage.get("complete")), duration_s=round(time.time() - started, 3)))

        hdrs = {k: v for k, v in resp.headers.items() if k.lower() != "content-type"}
        hdrs["cache-control"] = "no-cache"
        hdrs["x-accel-buffering"] = "no"
        return StreamingResponse(passthrough(), status_code=resp.status, headers=hdrs, media_type="text/event-stream")

    @app.post("/v1/messages")
    async def messages(request: Request) -> Response:
        return await handle(request, "/v1/messages")

    @app.post("/v1/messages/count_tokens")
    async def count_tokens(request: Request) -> Response:
        return await handle(request, "/v1/messages/count_tokens")

    @app.get("/pc/status")
    async def pc_status(request: Request) -> JSONResponse:
        """Team/budget/window for the Creator status line (CRT-03), same builder token."""
        registry: BuilderRegistry = state["registry"]
        try:
            p = registry.authorize(extract_token(request))
        except GatewayDenied as e:
            return JSONResponse({"state": e.code, "message": e.message}, status_code=200)
        st = registry._load()
        team, event = st["teams"][p.team_id], st["events"][p.event_id]
        end = event["window_end"].replace("Z", "+00:00")
        from datetime import UTC, datetime

        left = int((datetime.fromisoformat(end) - datetime.now(UTC)).total_seconds())
        used_pct = round(100 * registry.team_used(p.team_id) / max(1, int(team["quota_tokens"])), 1)
        return JSONResponse({"state": "ok", "team": team.get("name", p.team_id), "event": event.get("name", p.event_id),
                             "budget_used_pct": used_pct, "window_seconds_left": max(0, left)})

    @app.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    async def unknown(rest: str, request: Request) -> JSONResponse:
        record({"ts": time.time(), "path": "/" + rest, "method": request.method, "outcome": "not_found"})
        return JSONResponse({"type": "error", "error": {"type": "not_found_error", "message": f"PathCreators gateway: /{rest} is not served"}}, status_code=404)

    return app


def _app_from_env() -> FastAPI:
    logging.basicConfig(level=os.environ.get("PC_LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    return create_app(load_config(os.environ["PC_GATEWAY_CONFIG"]))


def __getattr__(name: str) -> Any:  # lazy `gateway.app:app` for uvicorn
    if name == "app":
        return _app_from_env()
    raise AttributeError(name)
