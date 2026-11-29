"""The test-port helpers (tests/ports.py): ports are picked at runtime, and a server process
counts as started only when it is the one listening, never another run's server."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.ports import bound_socket, free_port, free_ports, wait_for_port

LISTEN = (
    "import socket, sys, time\n"
    "s = socket.socket(); s.bind(('127.0.0.1', int(sys.argv[1]))); s.listen()\n"
    "time.sleep(60)\n"
)
IDLE = "import time; time.sleep(60)"


@pytest.fixture
def procs() -> Iterator[list[subprocess.Popen[bytes]]]:
    started: list[subprocess.Popen[bytes]] = []
    yield started
    for proc in started:
        proc.kill()
        proc.wait(timeout=5)


def spawn(procs: list[subprocess.Popen[bytes]], code: str, *args: str) -> subprocess.Popen[bytes]:
    proc = subprocess.Popen([sys.executable, "-c", code, *args])  # noqa: S603 - our own code
    procs.append(proc)
    return proc


def test_free_ports_are_distinct_and_bindable() -> None:
    ports = free_ports(5)
    assert len(set(ports)) == 5
    assert all(1024 < p < 65536 for p in ports)
    with bound_socket(free_port()) as s:
        assert s.getsockname()[0] == "127.0.0.1"


def test_bound_socket_holds_its_port() -> None:
    with bound_socket() as held:
        port = held.getsockname()[1]
        assert port != 0
        with pytest.raises(OSError, match="in use"):
            bound_socket(port)


def test_waits_for_our_own_server(procs: list[subprocess.Popen[bytes]]) -> None:
    port = free_port()
    wait_for_port(port, spawn(procs, LISTEN, str(port)), timeout=10)


def test_a_server_that_exits_is_reported(
    procs: list[subprocess.Popen[bytes]], tmp_path: Path
) -> None:
    log = tmp_path / "server.log"
    log.write_text("Address already in use\n")
    proc = spawn(procs, "raise SystemExit(1)")
    with pytest.raises(RuntimeError, match="exited:\nAddress already in use"):
        wait_for_port(free_port(), proc, log, timeout=10)


@pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="needs /proc (Linux)")
def test_someone_elses_server_on_the_port_is_not_ours(
    procs: list[subprocess.Popen[bytes]],
) -> None:
    """Another run got the port first: our process never listens, and the wait fails instead
    of returning because *something* accepts connections there."""
    with bound_socket() as other:
        other.listen()
        port = other.getsockname()[1]
        with pytest.raises(RuntimeError, match="another process holds it"):
            wait_for_port(port, spawn(procs, IDLE), timeout=1)
