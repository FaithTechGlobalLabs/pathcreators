"""Drive an interactive (TUI) command in a pseudo-terminal and save what the screen shows.

Used to see the things `claude -p` can't show: the status line, the startup
announcement, and how gateway errors render for a builder in the real UI.

Usage: tui_capture.py --out screen.txt [--send "text" --at 8]... -- <command...>
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import signal
import time

import pyte


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--duration", type=float, default=25)
    p.add_argument("--send", action="append", default=[], help="text to type (\\r appended)")
    p.add_argument("--at", action="append", type=float, default=[], help="seconds after start for each --send")
    p.add_argument("--snap", action="append", type=float, default=[], help="extra screen snapshots at these seconds")
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    a = p.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    cols, rows = 120, 40
    screen = pyte.Screen(cols, rows)
    stream = pyte.ByteStream(screen)
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["COLUMNS"], os.environ["LINES"] = str(cols), str(rows)
        os.execvp(cmd[0], cmd)
    import fcntl, struct, termios  # noqa: E401
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    start = time.time()
    sends = list(zip(a.at, a.send))
    snaps = sorted(a.snap)
    shots: list[str] = []

    def render() -> str:
        return "\n".join(line.rstrip() for line in screen.display).rstrip()

    while time.time() - start < a.duration:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            stream.feed(data)
            # answer terminal queries some TUIs send (cursor position / device attributes)
            if b"\x1b[6n" in data:
                os.write(fd, b"\x1b[1;1R")
            if b"\x1b[c" in data:
                os.write(fd, b"\x1b[?62c")
        t = time.time() - start
        while sends and t >= sends[0][0]:
            _, text = sends.pop(0)
            for ch in text.replace("\\r", "\r"):
                os.write(fd, ch.encode())
                time.sleep(0.02)
            time.sleep(0.3)
            os.write(fd, b"\r")
        while snaps and t >= snaps[0]:
            shots.append(f"===== t={snaps.pop(0):.0f}s =====\n" + render())
    shots.append(f"===== final t={time.time() - start:.0f}s =====\n" + render())
    try:
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.5)
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    with open(a.out, "w") as fh:
        fh.write("\n\n".join(shots) + "\n")
    print(shots[-1])


if __name__ == "__main__":
    main()
