"""Graceful draining on SIGTERM, so a rolling restart never cuts a builder's answer (E14.S2).

A gateway pod being replaced (a deploy, a node drain, a scale-down) gets SIGTERM. Uvicorn on
its own closes the listening socket at once and gives open connections a fixed time. That
loses requests in two ways: Envoy keeps sending new requests to the pod for a moment after
it starts terminating (endpoint removal takes time to reach every proxy), and a long SSE
answer is cut without a word. Here the shutdown runs in three steps instead:

1. **Stop being ready.** ``/readyz`` answers 503 and every response says
   ``connection: close``. The pod keeps serving for ``gateway_drain_propagation_seconds`` so
   requests already routed here by a proxy that hasn't caught up are still answered; then
   the listening socket closes.
2. **Let in-flight requests finish**, streams included, until ``gateway_drain_seconds``
   after SIGTERM. Streams keep renewing their quota lease while they run, as usual.
3. **At the bound**, every stream still open ends with the API's own ``overloaded_error``
   event (a whole-event boundary, never half an event). Claude Code retries it, and the
   retry lands on a ready replica. Each stream settles its quota lease on the way out (the
   same shielded path as any other end), before the process closes Redis and the database.

Then uvicorn's own shutdown: whatever is still open gets ``BACKSTOP_SECONDS`` and is then
cancelled; requests cancelled there get ``RECORD_SECONDS`` for their shielded cleanup (closing
the upstream connection, the usage record and lease settlement); only then does the lifespan
shutdown flush usage records and close Redis and the database, bounded by
``LIFESPAN_SECONDS``. The worst case from SIGTERM to exit is therefore
``gateway_drain_seconds + gateway_drain_cutoff_seconds + 0.1 + BACKSTOP_SECONDS +
RECORD_SECONDS + LIFESPAN_SECONDS``, and the
pod's ``terminationGracePeriodSeconds`` must exceed it: the chart refuses
``drain.seconds + drain.cutoffSeconds + 31`` or less.

A second signal while draining (Ctrl-C twice, a second SIGTERM) stops the drain at once and
exits without the lifespan shutdown, as uvicorn does.

``DrainingServer`` is a uvicorn ``Server`` whose ``shutdown`` runs the drain first; start it
with ``python -m pathcreators.gateway.proxy.serve`` (the chart does). ``serve.py`` installs one
``Drain`` for the process (``install``) before the app starts, wraps the app in
``DrainMiddleware`` and the ``ProxyService`` picks it up (``current``), so the gateway app
factory needs no change. Run any other way (tests, the uvicorn command line), nothing drains.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import anyio
import structlog
import uvicorn
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger(__name__)

BACKSTOP_SECONDS = 5.0
"""After the drain, how long uvicorn waits for connections still open before cancelling them."""
TRACKED_PREFIXES = ("/v1/", "/design/")
"""Requests the drain waits for: the Messages API and the design gateway's MCP endpoint
(E10.S1; stateless, JSON responses, so its requests are short)."""
LIFESPAN_SECONDS = 15.0
"""The lifespan shutdown's budget (usage-record flushes, closing Redis and the database): the
process stops waiting for it after this, so the chart's grace-period check holds."""
RECORD_SECONDS = 10.0
"""After that, how long cancelled requests get for their shielded cleanup: closing the upstream
connection (at most 5 s) and the usage record with its lease settlement (at most 5 s)."""


class StreamDrainedError(Exception):
    """The drain bound passed while this stream was still open."""


@dataclass
class DrainReport:
    in_flight_at_start: int = 0
    ended_at_bound: int = 0
    left_after_cutoff: int = 0
    seconds: float = 0.0
    aborted: bool = False


class Drain:
    """One process's drain state: whether it is draining, and what is still in flight.

    Only touched from the event loop, so plain counters are enough.
    """

    def __init__(self, prefixes: tuple[str, ...] = TRACKED_PREFIXES) -> None:
        self.prefixes = prefixes
        self.draining = False
        self.expired = False
        self.aborted = False
        self._in_flight = 0
        self._idle: anyio.Event | None = None  # made inside the event loop, on first use
        self._waiting: set[anyio.CancelScope] = set()
        """Streams waiting for their next chunk (cancelled at the bound)."""
        self._pauses: set[anyio.CancelScope] = set()
        """The drain's own waits (cancelled by ``abort``)."""

    @property
    def in_flight(self) -> int:
        return self._in_flight

    def enter(self) -> None:
        if self._in_flight == 0:
            self._idle = anyio.Event()
        self._in_flight += 1

    def leave(self) -> None:
        self._in_flight -= 1
        if self._in_flight == 0 and self._idle is not None:
            self._idle.set()

    def begin(self) -> None:
        self.draining = True

    def expire(self) -> None:
        """The bound has passed: wake every stream waiting for its next chunk."""
        self.expired = True
        for scope in list(self._waiting):
            scope.cancel()

    def abort(self) -> None:
        """Stop draining now (a second signal): cut the streams and end the drain's waits."""
        self.aborted = True
        self.expire()
        for scope in list(self._pauses):
            scope.cancel()

    async def pause(self, seconds: float) -> None:
        """Sleep up to ``seconds``; ``abort`` ends it early."""
        if self.aborted:
            return
        with anyio.CancelScope(deadline=anyio.current_time() + max(seconds, 0.0)) as scope:
            self._pauses.add(scope)
            try:
                await anyio.sleep_forever()
            finally:
                self._pauses.discard(scope)

    async def wait_idle(self, seconds: float) -> bool:
        """Wait up to ``seconds`` for nothing to be in flight (``abort`` ends it early). True
        if nothing is in flight."""
        if self.aborted:
            return self._in_flight == 0
        with anyio.CancelScope(deadline=anyio.current_time() + max(seconds, 0.0)) as scope:
            self._pauses.add(scope)
            try:
                while self._in_flight > 0 and self._idle is not None:
                    await self._idle.wait()
            finally:
                self._pauses.discard(scope)
        return self._in_flight == 0

    async def next_chunk(self, chunks: AsyncIterator[bytes]) -> bytes:
        """The stream's next chunk; ``StopAsyncIteration`` at its end, ``StreamDrainedError`` once
        the drain bound has passed.

        Every wait is registered, so ``expire`` can cut a stream even while its upstream is
        silent. The cancel scope is entered and left around the ``anext`` alone, never across
        the generator's ``yield``.
        """
        if self.expired:
            raise StreamDrainedError
        with anyio.CancelScope() as scope:
            self._waiting.add(scope)
            try:
                return await anext(chunks)
            finally:
                self._waiting.discard(scope)
        raise StreamDrainedError  # reached only when expire() cancelled the wait


_installed: Drain | None = None


def install(drain: Drain | None) -> Drain | None:
    """Make ``drain`` the process's drain (``serve.py``, before the app starts); ``None``
    removes it."""
    global _installed
    _installed = drain
    return drain


def current() -> Drain:
    """The process's drain, or a fresh one that never drains when none is installed."""
    return _installed if _installed is not None else Drain()


class DrainMiddleware:
    """Counts the gateway requests in flight (``/v1/…`` and ``/design/…``, from arrival until
    the last byte of the response, streams included). While draining, ``/readyz`` answers 503
    (the pod leaves the Service's endpoints) and every response asks the client to close the
    connection, so Envoy stops reusing connections to this pod."""

    def __init__(self, app: ASGIApp, drain: Drain) -> None:
        self.app = app
        self.drain = drain

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        drain = self.drain

        async def closing(message: Message) -> None:
            if message["type"] == "http.response.start" and drain.draining:
                headers = [(k, v) for k, v in message.get("headers", []) if k != b"connection"]
                message = {**message, "headers": [*headers, (b"connection", b"close")]}
            await send(message)

        if drain.draining and scope["path"] == "/readyz":
            await closing(
                {
                    "type": "http.response.start",
                    "status": 503,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"status":"draining"}'})
            return
        if not scope["path"].startswith(drain.prefixes):
            await self.app(scope, receive, closing)
            return
        drain.enter()
        try:
            await self.app(scope, receive, closing)
        finally:
            drain.leave()


async def run_drain(
    drain: Drain,
    *,
    propagation_seconds: float,
    drain_seconds: float,
    cutoff_seconds: float,
    stop_listening: Callable[[], None],
) -> DrainReport:
    """Steps 1 to 3 of the module docstring. Returns what happened, for the log."""
    started = time.monotonic()
    report = DrainReport(in_flight_at_start=drain.in_flight)
    drain.begin()
    log.info(
        "gateway.drain.begin",
        in_flight=drain.in_flight,
        propagation_seconds=propagation_seconds,
        drain_seconds=drain_seconds,
    )
    await drain.pause(propagation_seconds)
    stop_listening()
    remaining = drain_seconds - (time.monotonic() - started)
    if not await drain.wait_idle(remaining) and not drain.aborted:
        report.ended_at_bound = drain.in_flight
        log.warning("gateway.drain.bound_reached", still_in_flight=drain.in_flight)
        drain.expire()
        if not await drain.wait_idle(cutoff_seconds):
            report.left_after_cutoff = drain.in_flight
    report.seconds = round(time.monotonic() - started, 3)
    report.aborted = drain.aborted
    log.info(
        "gateway.drain.done",
        aborted=drain.aborted,
        in_flight_at_start=report.in_flight_at_start,
        ended_at_bound=report.ended_at_bound,
        left_after_cutoff=report.left_after_cutoff,
        seconds=report.seconds,
    )
    return report


class DrainingServer(uvicorn.Server):
    """Uvicorn, with the drain run before its shutdown, and its shutdown waiting for cancelled
    requests' shielded cleanup before the lifespan shutdown (see the module docstring)."""

    def __init__(
        self,
        config: uvicorn.Config,
        drain: Drain,
        *,
        propagation_seconds: float,
        drain_seconds: float,
        cutoff_seconds: float,
    ) -> None:
        super().__init__(config)
        self.drain = drain
        self.propagation_seconds = propagation_seconds
        self.drain_seconds = drain_seconds
        self.cutoff_seconds = cutoff_seconds
        self.report: DrainReport | None = None

    def handle_exit(self, sig: int, frame: object) -> None:
        again = self.should_exit
        super().handle_exit(sig, frame)  # type: ignore[arg-type]
        if again:  # a second signal while shutting down: stop the drain now
            self.force_exit = True
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                self.drain.aborted = True
                return
            loop.call_soon_threadsafe(self.drain.abort)

    def stop_listening(self) -> None:
        for server in getattr(self, "servers", []):
            server.close()

    async def shutdown(self, sockets: list | None = None) -> None:  # type: ignore[type-arg]
        try:
            if not self.force_exit:
                self.report = await run_drain(
                    self.drain,
                    propagation_seconds=self.propagation_seconds,
                    drain_seconds=self.drain_seconds,
                    cutoff_seconds=self.cutoff_seconds,
                    stop_listening=self.stop_listening,
                )
            await self._close(sockets)
        finally:
            if current() is self.drain:
                install(None)  # a later app in this process starts undrained

    def _busy(self) -> bool:
        state = self.server_state
        return bool(state.connections or state.tasks) and not self.force_exit

    async def _close(self, sockets: list | None) -> None:  # type: ignore[type-arg]
        """Uvicorn 0.55's ``Server.shutdown``, with the wait for cancelled requests' cleanup
        added before the lifespan shutdown."""
        self.stop_listening()
        for sock in sockets or []:
            sock.close()
        for connection in list(self.server_state.connections):
            connection.shutdown()
        await asyncio.sleep(0.1)
        try:
            async with asyncio.timeout(BACKSTOP_SECONDS):
                while self._busy():  # noqa: ASYNC110 - uvicorn exposes sets, not events
                    await asyncio.sleep(0.1)
        except TimeoutError:
            log.warning("gateway.shutdown.backstop", cancelled=len(self.server_state.tasks))
            for task in self.server_state.tasks:
                task.cancel(msg="Task cancelled, timeout graceful shutdown exceeded")
        if self.force_exit:
            return
        if not await self.drain.wait_idle(RECORD_SECONDS):
            log.error("gateway.shutdown.cleanup_unfinished", in_flight=self.drain.in_flight)
        try:
            async with asyncio.timeout(LIFESPAN_SECONDS):
                await self.lifespan.shutdown()
        except TimeoutError:
            log.error("gateway.shutdown.lifespan_timeout", seconds=LIFESPAN_SECONDS)
