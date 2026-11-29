"""Ports for test servers, always chosen at runtime.

Several test runs share this machine (parallel agents, worktrees, CI), so a test never uses a
fixed port: one run would reach another run's server. Instead:

* an in-process server binds port 0 itself: ``bound_socket()`` hands it a socket the kernel
  has already given a free port (pass it to ``uvicorn.Server.run(sockets=[...])``), so no
  other process can take that port in between;
* a server started as a subprocess gets ports from ``free_ports()`` (bound to port 0, the
  number read back, then released) and ``wait_for_port()`` waits until *that process* is
  the one listening. If anything else got the port first, it fails loudly instead of letting
  the test talk to someone else's server.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import time
from pathlib import Path

HOST = "127.0.0.1"


def bound_socket(port: int = 0, host: str = HOST) -> socket.socket:
    """A TCP socket bound to ``host`` (port 0: a free port the kernel picks). Read the port
    with ``sock.getsockname()[1]``; the server that takes the socket calls ``listen()``."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    return sock


def free_ports(count: int, host: str = HOST) -> list[int]:
    """``count`` distinct ports that were free a moment ago (for servers in subprocesses,
    which bind them themselves; use ``wait_for_port`` to be sure they got them)."""
    with contextlib.ExitStack() as stack:
        socks = [stack.enter_context(bound_socket(0, host)) for _ in range(count)]
        return [s.getsockname()[1] for s in socks]


def free_port(host: str = HOST) -> int:
    return free_ports(1, host)[0]


def wait_for_port(
    port: int, proc: subprocess.Popen[bytes], log: Path | None = None, timeout: float = 30
) -> None:
    """Wait until ``proc`` (or a process it started) listens on ``port`` on this machine.

    Raises if the process exits first (typically: the port was taken, the log says so) or
    if, at the deadline, the port is held by another process. Where ``/proc`` is missing
    (macOS) it falls back to "something accepts connections"."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"the server for port {port} exited:\n{_tail(log)}")
        owned = _listened_by(port, proc.pid)
        if owned is None:
            with socket.socket() as s:
                if s.connect_ex((HOST, port)) == 0:
                    return
        elif owned:
            return
        time.sleep(0.1)
    taken = _listened_by(port, proc.pid) is False and bool(_listening_inodes(port))
    reason = "another process holds it" if taken else "nothing listens on it"
    raise RuntimeError(f"the server for port {port} did not start ({reason}):\n{_tail(log)}")


def _tail(log: Path | None) -> str:
    if log is None:
        return ""
    try:
        return log.read_text(errors="replace")[-3000:]
    except OSError:
        return ""


def _listening_inodes(port: int) -> set[str]:
    """Socket inodes listening on ``port`` (any address), from /proc/net/tcp{,6}."""
    inodes: set[str] = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            if (
                len(fields) > 9
                and fields[3] == "0A"
                and int(fields[1].rsplit(":", 1)[1], 16) == port
            ):
                inodes.add(fields[9])
    return inodes


def _listened_by(port: int, pid: int) -> bool | None:
    """Whether ``pid`` or one of its descendants listens on ``port``; None without /proc."""
    if not Path("/proc/net/tcp").exists():
        return None
    inodes = _listening_inodes(port)
    if not inodes:
        return False
    wanted = {f"socket:[{inode}]" for inode in inodes}
    for p in _family(pid):
        with contextlib.suppress(OSError):
            for fd in os.listdir(f"/proc/{p}/fd"):
                with contextlib.suppress(OSError):
                    if os.readlink(f"/proc/{p}/fd/{fd}") in wanted:
                        return True
    return False


def _family(pid: int) -> set[int]:
    """``pid`` and all its descendants."""
    children: dict[int, list[int]] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        with contextlib.suppress(OSError, ValueError, IndexError):
            stat = Path(f"/proc/{entry}/stat").read_text()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
            children.setdefault(ppid, []).append(int(entry))
    family, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in family:
            family.add(p)
            todo.extend(children.get(p, []))
    return family
