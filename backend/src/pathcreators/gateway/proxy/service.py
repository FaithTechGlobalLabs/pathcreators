"""The streaming proxy: access check → body → model policy → pool → passthrough (GW-03).

Promoted from the E02.S1 spike (``spikes/E02.S1/gateway/app.py``), which ran the real Claude
Code CLI through this path: streaming, tool use, a 286 s session, mid-stream failover.

* The access pipeline runs first, before the body is read: refused requests cost nothing.
* The body is read with the 32 MiB limit and forwarded as received unless the model changes.
* The event's routing policy is evaluated for every request (``providers/policy.py``, cached
  with invalidation in ``providers/routing.py``): allowed models, tiers, upstream types.
* The pool is dispatched and the first chunk is *peeked*, so an upstream that accepts and
  then dies before sending anything still fails over invisibly.
* Streams pass through byte for byte. A tap reads usage and watches for ``message_stop``;
  a stream that ends without it, or whose upstream drops, ends with the API's own ``error``
  event (``overloaded_error``: Claude Code retries, and the retry lands on a healthy
  upstream) and the upstream's circuit opens.
* Only metadata is recorded (``usage.py``, GW-10). See ``privacy.py``.
* On SIGTERM, streams run to their end, up to the drain bound; one still open then ends
  with a retryable ``overloaded_error`` event and settles its quota lease (``drain.py``).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeVar

import anyio
import httpx2 as httpx
import sentry_sdk
import structlog
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from pathcreators.domain.upstreams.spec import valid_model_id
from pathcreators.gateway.access.pipeline import AccessDenied, AccessPipeline, Caller
from pathcreators.gateway.providers.base import UpstreamRequest, UpstreamStreamError
from pathcreators.gateway.providers.live import LivePool
from pathcreators.gateway.providers.policy import PolicySource, RoutingPolicy
from pathcreators.gateway.providers.pool import (
    Attempt,
    DispatchResult,
    NoUpstreamAvailableError,
    Pool,
    RequestTooLargeError,
    classify_transport,
)
from pathcreators.gateway.providers.sse import SSEAligner, parse_events
from pathcreators.gateway.proxy.body import (
    BodyAmbiguous,
    BodyNotJson,
    BodyTooLarge,
    extract_token,
    parse_object_off_loop,
    read_limited,
    safe_model_name,
)
from pathcreators.gateway.proxy.drain import Drain, StreamDrainedError, current
from pathcreators.gateway.proxy.errors import (
    GATEWAY_MESSAGES,
    GatewayError,
    stream_error_event,
)
from pathcreators.gateway.proxy.metrics import (
    GATEWAY,
    UPSTREAM_ERROR_REASONS,
    gateway_metrics,
    status_class,
)
from pathcreators.gateway.proxy.usage import InFlightHooks, UsageRecord, UsageSink

log = structlog.get_logger(__name__)

STREAM_HEADERS = {"cache-control": "no-cache", "x-accel-buffering": "no"}
USAGE_SINK_TIMEOUT_SECONDS = 5.0
CLOSE_TIMEOUT_SECONDS = 5.0
CLEANUP_TIMEOUT_SECONDS = 15.0
CHARS_PER_TOKEN = 4
HOOK_TIMEOUT_SECONDS = 2.0
_T = TypeVar("_T")


class GatewayInternalError(RuntimeError):
    """Reported in place of an unexpected exception: same traceback, a message that names
    only the exception type, so an exception text can never carry content to Sentry."""


def report_internal(error: BaseException, where: str) -> None:
    log.error("gateway.internal_error", where=where, error_type=type(error).__name__)
    clean = GatewayInternalError(f"{type(error).__name__} in {where}").with_traceback(
        error.__traceback__
    )
    sentry_sdk.capture_exception(clean)


def web_searches(usage: dict[str, object]) -> int:
    """``usage.server_tool_use.web_search_requests``, or 0 (F-11)."""
    tools = usage.get("server_tool_use")
    value = tools.get("web_search_requests") if isinstance(tools, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


@dataclass
class StreamTally:
    """Usage and completeness from the SSE events (a passive tap: nothing is changed). The
    proxy forwards only whole events, so the partial event of a cut stream is never sent:
    the builder gets the complete events, then one clean ``error`` event."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    complete: bool = False
    upstream_error: bool = False
    web_search_requests: int = 0
    final_usage: bool = False
    """A ``message_delta`` with usage arrived (the API's final count)."""
    streamed_chars: int = 0
    """Characters of generated text, tool input and thinking seen in deltas: the basis of an
    estimate when the stream is cut before the final usage."""

    def feed(self, complete: bytes) -> None:
        """Read the events in ``complete`` (bytes that end at an event boundary)."""
        for event in parse_events(complete):
            if event.event == "message_stop":
                self.complete = True
            elif event.event == "error":
                self.upstream_error = True
            elif event.event in ("message_start", "message_delta", "content_block_delta"):
                try:
                    data = event.json()
                except ValueError:
                    continue  # still forwarded as is; just not metered
                if not isinstance(data, dict):
                    continue
                if event.event == "content_block_delta":
                    self._delta(data)
                else:
                    self._usage(event.event, data)

    def _delta(self, data: dict[str, object]) -> None:
        delta = data.get("delta")
        if isinstance(delta, dict):
            for key in ("text", "partial_json", "thinking"):
                value = delta.get(key)
                if isinstance(value, str):
                    self.streamed_chars += len(value)

    def estimated_output_tokens(self) -> int:
        """About four characters per token (no tokenizer on the hot path)."""
        return -(-self.streamed_chars // CHARS_PER_TOKEN)

    def _usage(self, kind: str, data: dict[str, object]) -> None:
        holder = data.get("message") if kind == "message_start" else data
        usage = holder.get("usage") if isinstance(holder, dict) else None
        if not isinstance(usage, dict):
            return
        if kind == "message_delta":
            self.final_usage = True

        def number(key: str) -> int | None:
            value = usage.get(key)
            return value if isinstance(value, int) and value >= 0 else None

        if (value := number("input_tokens")) is not None:
            self.input_tokens = max(self.input_tokens, value)
        if (value := number("output_tokens")) is not None:
            self.output_tokens = max(self.output_tokens, value)
        if (value := number("cache_creation_input_tokens")) is not None:
            self.cache_creation_input_tokens = max(self.cache_creation_input_tokens, value)
        if (value := number("cache_read_input_tokens")) is not None:
            self.cache_read_input_tokens = max(self.cache_read_input_tokens, value)
        self.web_search_requests = max(self.web_search_requests, web_searches(usage))


class ProxyService:
    def __init__(
        self,
        *,
        access: AccessPipeline,
        upstreams: LivePool,
        policies: PolicySource,
        usage: UsageSink,
        max_request_bytes: int,
        dispatch_rounds: int = 3,
        quota_hooks: InFlightHooks | None = None,
        lease_renew_seconds: float = 30.0,
        drain: Drain | None = None,
    ) -> None:
        self.access = access
        self.upstreams = upstreams
        self.policies = policies
        self.usage = usage
        self.max_request_bytes = max_request_bytes
        self.dispatch_rounds = dispatch_rounds
        self.quota_hooks = quota_hooks
        self.lease_renew_seconds = lease_renew_seconds
        self.drain = drain or current()  # the process's drain when serve.py installed one

    async def _hook(self, call: Awaitable[None], what: str) -> None:
        """A quota hook is advisory: bounded in time, and its failure never fails the request."""
        try:
            with anyio.move_on_after(HOOK_TIMEOUT_SECONDS):
                await call
        except Exception as error:
            report_internal(error, f"quota {what}")

    async def _renewing(self, usage: UsageRecord, work: Awaitable[_T]) -> _T:
        """Await ``work`` while keeping the request's quota lease alive (E14.S6 R-22).

        A stream renews its lease as its chunks pass, but nothing else did: a non-streaming
        request (or a slow first byte) that outlived the lease lost its concurrency slot and
        its reservation before it settled, so both checks stopped holding."""
        hooks = self.quota_hooks
        if hooks is None or usage.quota_lease is None:
            return await work

        async def renew_forever() -> None:
            while True:
                await asyncio.sleep(self.lease_renew_seconds)
                await self._hook(hooks.renew(usage), "renew")

        renewer = asyncio.ensure_future(renew_forever())
        try:
            return await work
        finally:
            renewer.cancel()  # not awaited: that could swallow a cancellation of our own

    async def handle(self, request: Request, route: str) -> Response:
        started = time.perf_counter()
        usage = UsageRecord(route=route, started_at=time.time())
        try:
            return await self._handle(request, route, started, usage)
        except Exception as error:
            report_internal(error, route)
            usage.outcome = "internal_error"
            failure = GatewayError(500, "internal", GATEWAY_MESSAGES["internal"])
            return await self._finish(failure.response(), usage, started)

    async def _finish(
        self, response: Response, usage: UsageRecord, started: float, *, denied: bool = False
    ) -> Response:
        usage.status = response.status_code
        usage.duration_s = round(time.perf_counter() - started, 3)
        m = gateway_metrics()
        cls = "denied" if denied else status_class(response.status_code)
        m.requests.labels(gateway=GATEWAY, route=usage.route, status_class=cls).inc()
        m.duration.labels(gateway=GATEWAY, route=usage.route).observe(usage.duration_s)
        await self._record(usage)
        return response

    async def _record(self, usage: UsageRecord) -> None:
        """A failing or hanging usage sink never breaks (or holds up) the builder's request.
        Bounded in time, because it also runs inside shielded scopes that a cancellation
        can't interrupt."""
        try:
            with anyio.move_on_after(USAGE_SINK_TIMEOUT_SECONDS) as scope:
                await self.usage.record(usage)
            if scope.cancelled_caught:
                log.error("gateway.usage_sink_timeout", route=usage.route)
        except Exception as error:
            report_internal(error, "usage sink")

    async def _handle(
        self, request: Request, route: str, started: float, usage: UsageRecord
    ) -> Response:
        headers = {k.lower(): v for k, v in request.headers.items()}
        try:
            grant = await self.access.authorize(
                Caller(
                    token=extract_token(headers),
                    now=datetime.now(UTC),
                    route=route,
                    content_length=_declared_length(headers),
                )
            )
        except AccessDenied as denial:
            usage.outcome = f"denied:{denial.code}"
            return await self._finish(
                GatewayError.from_denial(denial).response(), usage, started, denied=True
            )
        usage.builder_id, usage.team_id = grant.builder_id, grant.team_id
        usage.event_id, usage.token_id = grant.event_id, grant.token_id
        usage.quota_lease = grant.quota_lease
        usage.quota_reserved_micros = grant.quota_reserved

        try:
            raw = await read_limited(request, self.max_request_bytes)
            body = await parse_object_off_loop(raw)
        except BodyTooLarge:
            usage.outcome = "refused:too_large"
            limit_mib = self.max_request_bytes // (1024 * 1024)
            error = GatewayError(
                413, "too_large", GATEWAY_MESSAGES["too_large"].format(limit=limit_mib)
            )
            return await self._finish(error.response(), usage, started)
        except BodyNotJson:
            usage.outcome = "refused:invalid_json"
            error = GatewayError(400, "invalid_json", GATEWAY_MESSAGES["invalid_json"])
            return await self._finish(error.response(), usage, started)
        except BodyAmbiguous:
            usage.outcome = "refused:ambiguous_json"
            error = GatewayError(400, "invalid_request", GATEWAY_MESSAGES["ambiguous_json"])
            return await self._finish(error.response(), usage, started)
        usage.request_bytes = len(raw)
        usage.stream = bool(body.get("stream"))

        requested = body.get("model")
        usage.requested_model = safe_model_name(requested)
        if requested not in (None, "") and not valid_model_id(requested):
            # Before any policy or upstream: a model id can end up in a cloud URL path.
            usage.outcome = "refused:invalid_model"
            error = GatewayError(400, "invalid_model", GATEWAY_MESSAGES["invalid_model"])
            return await self._finish(error.response(), usage, started)
        policy = await self.policies.policy_for(grant.event_id)
        decision = policy.resolve_model(requested if isinstance(requested, str) else "")
        if decision.model is None:
            usage.outcome = "refused:model_not_allowed"
            message = GATEWAY_MESSAGES["model_not_allowed"].format(
                model=usage.requested_model, allowed=", ".join(policy.allowed_models)
            )
            error = GatewayError(429, "model_not_allowed", message)
            return await self._finish(error.response(), usage, started, denied=True)
        if decision.model != requested:
            body = {**body, "model": decision.model}
            raw = json.dumps(body, separators=(",", ":")).encode()
        max_tokens = body.get("max_tokens")
        if isinstance(max_tokens, int) and not isinstance(max_tokens, bool) and max_tokens > 0:
            usage.max_output_tokens = max_tokens
        if self.quota_hooks is not None and usage.quota_lease is not None:
            await self._hook(
                self.quota_hooks.top_up(
                    usage,
                    decision.model,
                    max_tokens if isinstance(max_tokens, int) else 4096,
                    len(raw),
                ),
                "top-up",
            )

        upstream_request = UpstreamRequest(
            path=route, raw=raw, body=body, headers=headers, query=request.url.query
        )
        pool = await self.upstreams.pool()
        try:
            result, attempts, retry_after = await self._renewing(
                usage, self._dispatch(pool, upstream_request, policy)
            )
        except RequestTooLargeError:
            # Waiting won't help: say so plainly instead of "capacity busy" (400, no retry).
            usage.outcome = "refused:too_large_for_models"
            error = GatewayError(
                400, "too_large_for_models", GATEWAY_MESSAGES["too_large_for_models"]
            )
            return await self._finish(error.response(), usage, started)
        usage.attempts = [a.describe() for a in attempts]
        self._count_attempts(attempts)
        if result is None:
            # Not a retryable 529: Claude Code would retry it ~10 times, multiplying the load
            # on upstreams that are already tripped or rate-limited (review finding).
            usage.outcome = "capacity_busy"
            wait = retry_after or max(1, int(pool.cooldown_seconds))
            message = GATEWAY_MESSAGES["capacity_busy"].format(seconds=wait)
            busy = GatewayError(429, "capacity_busy", message).response()
            busy.headers["retry-after"] = str(wait)
            return await self._finish(busy, usage, started)

        usage.upstream = result.upstream.name
        usage.served_model = safe_model_name(result.response.served_model)
        response = result.response
        if not usage.stream or response.status >= 400 or route.endswith("/count_tokens"):
            return await self._buffered(pool, result, usage, started)

        state = _StreamState()

        async def abandoned() -> None:
            # The builder went away before the stream started (Esc while waiting for the
            # first token): the generator never ran, so its cleanup never will. Do it here.
            if not state.started:
                await result.response.close()
                usage.outcome = "client_disconnected"
                usage.abandoned = True  # nothing streamed, so nothing measured (F-11)
                usage.status = response.status
                usage.duration_s = round(time.perf_counter() - started, 3)
                await self._record(usage)

        return GuardedStreamingResponse(
            self._passthrough(pool, result, usage, started, state),
            cleanup=abandoned,
            status_code=response.status,
            headers={
                **{k: v for k, v in response.headers.items() if k != "content-type"},
                **STREAM_HEADERS,
            },
            media_type="text/event-stream",
        )

    async def _dispatch(
        self, pool: Pool, request: UpstreamRequest, policy: RoutingPolicy | None = None
    ) -> tuple[DispatchResult | None, list[Attempt], int | None]:
        attempts: list[Attempt] = []
        tried: set[str] = set()  # each upstream at most once per request, across rounds
        for _ in range(self.dispatch_rounds):
            budget = pool.max_attempts - sum(1 for a in attempts if a.reason != "unavailable")
            try:
                result = await pool.dispatch(request, exclude=tried, budget=budget, policy=policy)
            except NoUpstreamAvailableError as none:
                attempts += none.attempts
                return None, attempts, none.retry_after
            attempts += result.attempts
            iterator = aiter(result.response.body)
            try:
                first = await anext(iterator)
            except StopAsyncIteration:
                first = b""
            except BaseException as error:
                if not isinstance(error, httpx.HTTPError | UpstreamStreamError):
                    # Cancelled, or a bug: don't leak the connection.
                    with anyio.CancelScope(shield=True), anyio.move_on_after(CLOSE_TIMEOUT_SECONDS):
                        await result.response.close()
                    raise
                # Accepted, then died (or sent a broken or error frame, e.g. a Bedrock exception
                # frame) before the first byte reached the builder: invisible failover.
                reason = (
                    "invalid_response"
                    if isinstance(error, UpstreamStreamError)
                    else classify_transport(error)
                )
                attempts[-1] = Attempt(result.upstream.name, "error", reason)
                await pool.mark_failure(
                    result.upstream.name, f"died before first byte: {type(error).__name__}"
                )
                await result.response.close()
                continue
            result.response.body = _prepend(first, iterator)
            return result, attempts, None
        return None, attempts, None

    def _count_attempts(self, attempts: list[Attempt]) -> None:
        m = gateway_metrics()
        for attempt in attempts:
            if attempt.reason == "unavailable":
                continue  # never reached the upstream (no credential, adapter not built)
            m.upstream_requests.labels(
                gateway=GATEWAY, upstream=attempt.upstream, outcome=attempt.outcome
            ).inc()
            if attempt.reason in UPSTREAM_ERROR_REASONS:
                m.upstream_errors.labels(
                    gateway=GATEWAY, upstream=attempt.upstream, reason=attempt.reason
                ).inc()

    def _count_tokens(self, usage: UsageRecord) -> None:
        m = gateway_metrics()
        model = usage.served_model
        inputs = (
            usage.input_tokens + usage.cache_creation_input_tokens + usage.cache_read_input_tokens
        )
        if inputs:
            m.tokens.labels(gateway=GATEWAY, model=model, direction="input").inc(inputs)
        if usage.output_tokens:
            m.tokens.labels(gateway=GATEWAY, model=model, direction="output").inc(
                usage.output_tokens
            )

    async def _buffered(
        self,
        pool: Pool,
        result: DispatchResult,
        usage: UsageRecord,
        started: float,
    ) -> Response:
        response = result.response
        data = await self._renewing(usage, response.read_all())
        usage.response_bytes = len(data)
        if response.status < 400:
            usage.outcome, usage.complete = "ok", True
            usage.output_estimated = usage.output_estimated or response.usage_estimated
            if usage.route == "/v1/messages":
                self._usage_from_message(data, usage)
                self._count_tokens(usage)
            await pool.mark_success(result.upstream.name)
        else:
            usage.outcome = "upstream_error"
        return await self._finish(
            Response(
                data,
                status_code=response.status,
                headers={k: v for k, v in response.headers.items() if k != "content-type"},
                media_type=response.headers.get("content-type", "application/json"),
            ),
            usage,
            started,
        )

    @staticmethod
    def _usage_from_message(data: bytes, usage: UsageRecord) -> None:
        try:
            message = json.loads(data)
        except ValueError:
            return
        found = message.get("usage") if isinstance(message, dict) else None
        if isinstance(found, dict):
            for key in (
                "input_tokens",
                "output_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            ):
                value = found.get(key)
                if isinstance(value, int) and value >= 0:
                    setattr(usage, key, value)
            usage.web_search_requests = web_searches(found)

    async def _passthrough(
        self,
        pool: Pool,
        result: DispatchResult,
        usage: UsageRecord,
        started: float,
        state: _StreamState,
    ) -> AsyncIterator[bytes]:
        state.started = True
        m = gateway_metrics()
        name = result.upstream.name
        tally = StreamTally()
        renewed_at = time.monotonic()
        first_byte = True
        error_event: bytes | None = None
        m.active_streams.labels(gateway=GATEWAY).inc()
        chunks = aiter(result.response.body)
        try:
            aligner = SSEAligner()
            while True:
                try:
                    chunk = await self.drain.next_chunk(chunks)
                except StopAsyncIteration:
                    break
                complete = aligner.feed(chunk)  # whole events only (see providers/sse.py)
                if not complete:
                    continue
                if first_byte:
                    first_byte = False
                    m.time_to_first_token.labels(gateway=GATEWAY).observe(
                        time.perf_counter() - started
                    )
                tally.feed(complete)
                usage.response_bytes += len(complete)
                if (
                    self.quota_hooks is not None
                    and time.monotonic() - renewed_at >= self.lease_renew_seconds
                ):
                    renewed_at = time.monotonic()
                    await self._hook(self.quota_hooks.renew(usage), "renew")
                yield complete
            if tally.complete and aligner.pending.strip():
                yield aligner.pending  # trailing bytes after message_stop: pass them on
            if tally.upstream_error:
                # The upstream sent its own error event; Claude Code already has it.
                usage.outcome = "upstream_error_event"
                await pool.mark_failure(name, "error event in stream")
            elif not tally.complete:
                raise UpstreamStreamError("stream ended without message_stop")
            else:
                usage.outcome, usage.complete = "ok", True
                await pool.mark_success(name)
        except StreamDrainedError:
            # The gateway is shutting down and the drain bound passed: not the upstream's
            # fault (no circuit opens). Claude Code retries on a ready replica.
            usage.outcome = "drained"
            error_event = stream_error_event(GATEWAY_MESSAGES["gateway_restarting"])
        except UpstreamStreamError:
            usage.outcome = "truncated"
            await pool.mark_failure(name, "truncated stream")
            self._count_stream_failure(name, "invalid_response")
            error_event = stream_error_event(GATEWAY_MESSAGES["stream_truncated"])
        except httpx.HTTPError as error:
            usage.outcome = "upstream_dropped"
            await pool.mark_failure(name, f"dropped mid-stream: {type(error).__name__}")
            self._count_stream_failure(name, classify_transport(error))
            error_event = stream_error_event(GATEWAY_MESSAGES["stream_dropped"])
        except Exception as error:
            usage.outcome = "internal_error"
            report_internal(error, f"{usage.route} stream")
            error_event = stream_error_event(GATEWAY_MESSAGES["internal"])
        except BaseException:  # the builder went away (cancellation): nothing more to send
            usage.outcome = "client_disconnected"
            raise
        finally:
            m.active_streams.labels(gateway=GATEWAY).dec()
            usage.input_tokens = tally.input_tokens
            usage.output_tokens = tally.output_tokens
            if not tally.final_usage and tally.streamed_chars:
                # Cut (Esc, a dropped upstream) before the final usage: charge an estimate.
                usage.output_tokens = max(usage.output_tokens, tally.estimated_output_tokens())
                usage.output_estimated = True
            if result.response.usage_estimated:
                usage.output_estimated = True  # a translated provider reported no usage
            usage.cache_creation_input_tokens = tally.cache_creation_input_tokens
            usage.cache_read_input_tokens = tally.cache_read_input_tokens
            usage.web_search_requests = tally.web_search_requests
            self._count_tokens(usage)
            usage.status = result.response.status
            usage.duration_s = round(time.perf_counter() - started, 3)
            m.requests.labels(
                gateway=GATEWAY, route=usage.route, status_class=status_class(usage.status)
            ).inc()
            m.duration.labels(gateway=GATEWAY, route=usage.route).observe(usage.duration_s)
            # Shielded: when the builder disconnects, the stream is cancelled, but the tokens
            # already streamed still have to be recorded (quota, E06.S3) and the upstream
            # connection closed.
            with anyio.CancelScope(shield=True):
                with anyio.move_on_after(CLOSE_TIMEOUT_SECONDS):
                    await result.response.close()
                await self._record(usage)  # bounded by its own timeout
        if error_event is not None:
            yield error_event

    @staticmethod
    def _count_stream_failure(name: str, reason: str) -> None:
        # The request was already counted (as accepted) when it was dispatched; count only
        # the failure, so one request is never two in the success ratio.
        m = gateway_metrics()
        if reason in UPSTREAM_ERROR_REASONS:
            m.upstream_errors.labels(gateway=GATEWAY, upstream=name, reason=reason).inc()


@dataclass
class _StreamState:
    started: bool = False


class GuardedStreamingResponse(StreamingResponse):
    """A streaming response that always runs ``cleanup`` once it is done, shielded from
    cancellation, even when it was cancelled before the body iterator ever started."""

    def __init__(
        self,
        content: AsyncIterator[bytes],
        *,
        cleanup: Callable[[], Awaitable[None]],
        status_code: int,
        headers: dict[str, str],
        media_type: str,
    ) -> None:
        super().__init__(content, status_code=status_code, headers=headers, media_type=media_type)
        self._cleanup = cleanup

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                # Cancelled while the iterator was paused at a ``yield``: close it, so its own
                # cleanup runs now rather than whenever it is garbage-collected. Bounded: a
                # shielded scope must never hang.
                with anyio.move_on_after(CLEANUP_TIMEOUT_SECONDS):
                    aclose = getattr(self.body_iterator, "aclose", None)
                    if aclose is not None:
                        await aclose()
                    await self._cleanup()


def _declared_length(headers: dict[str, str]) -> int | None:
    value = headers.get("content-length", "")
    return int(value) if value.isdigit() and len(value) < 12 else None


async def _prepend(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    if first:
        yield first
    async for chunk in rest:
        yield chunk
