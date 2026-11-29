"""What leaves the cluster and GitHub: bounded, cleaned, and with secrets removed.

App logs and build output are written by code the team controls, so they can hold anything:
a printed ``DATABASE_URL``, a token pasted into a debug line, a stack trace with a password.
Before a reading is stored or shown:

1. **Control characters go.** Terminal colour codes, C0 and C1 control characters,
   zero-width characters and bidirectional overrides are removed (tabs and newlines stay), so
   a log can't redraw a terminal or hide or reorder text.
2. **Secrets go** (``help.redaction.scrub``, the rules the help desk uses): vendor token
   shapes (GitHub, Anthropic, Stripe, Slack, AWS...), JWTs, ``Bearer``/``Basic`` credentials,
   private-key blocks, ``user:password@`` in URLs and ``password=…``-style assignments. Then
   the team's **own known secret values**, whatever their shape: the team database password
   and URL (and their URL-encoded forms), passed in as ``literals``.
3. **Then it is cut** to the last lines and bytes. Cutting happens after scrubbing and only
   at line boundaries, so a cut never leaves half a secret the rules no longer recognise; a
   partial first or last line from the server's own byte limit is dropped before scrubbing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from urllib.parse import quote, quote_plus

from pathcreators.help.redaction import REMOVED, scrub

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
# C0 (but tab and newline) and C1 controls, zero-width characters and bidirectional overrides
# (which can hide or reorder text a reader, or Claude, sees).
_CONTROL = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u2069\ufeff]"
)
MIN_LITERAL = 8
"""Shorter known values (a port, a short role name) are left to the patterns: replacing them
everywhere would mangle ordinary text and says nothing secret."""


def literal_variants(values: Iterable[str]) -> list[str]:
    """Each known secret as it may appear in a log: as is, and URL-encoded. Longest first,
    so a URL that contains a password is removed whole."""
    out: set[str] = set()
    for value in values:
        value = value.strip()
        if len(value) < MIN_LITERAL:
            continue
        out.update({value, quote(value, safe=""), quote_plus(value)})
    return sorted(out, key=len, reverse=True)


def clean(text: str) -> str:
    """Without terminal escapes, control, zero-width and bidi characters (tabs and newlines
    stay)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL.sub("", _ANSI.sub("", text))


def whole_lines(text: str, *, cut_start: bool, cut_end: bool) -> str:
    """Drop a first line that was cut by a tail read, and a last one cut by a byte limit."""
    if cut_start and "\n" in text:
        text = text.split("\n", 1)[1]
    if cut_end and not text.endswith("\n") and "\n" in text:
        text = text.rsplit("\n", 1)[0] + "\n"
    return text


@dataclass(frozen=True)
class Bounded:
    text: str
    removed: int
    """Secrets replaced with ``[removed]``."""
    truncated: bool
    """Lines were left out (only the end is kept)."""


def bound(text: str, *, max_lines: int, max_bytes: int, line_chars: int) -> tuple[str, bool]:
    """The last ``max_lines`` lines within ``max_bytes`` (UTF-8), each at most ``line_chars``."""
    lines = text.rstrip("\n").split("\n") if text.strip() else []
    truncated = len(lines) > max_lines
    lines = lines[-max_lines:]
    kept: list[str] = []
    size = 0
    for line in reversed(lines):
        if len(line) > line_chars:
            line = line[: line_chars - 1] + "…"
        need = len(line.encode()) + 1
        if size + need > max_bytes:
            truncated = True
            break
        kept.append(line)
        size += need
    kept.reverse()
    return "\n".join(kept), truncated


def redact(
    text: str,
    *,
    literals: Sequence[str] = (),
    max_lines: int,
    max_bytes: int,
    line_chars: int = 2000,
) -> Bounded:
    """Clean, scrub (patterns and the team's known values), then cut. See the module docs."""
    scrubbed = scrub(clean(text), literals=literals)
    out, truncated = bound(
        scrubbed.text, max_lines=max_lines, max_bytes=max_bytes, line_chars=line_chars
    )
    return Bounded(out, scrubbed.removed, truncated)


__all__ = ["REMOVED", "Bounded", "bound", "clean", "literal_variants", "redact", "whole_lines"]
