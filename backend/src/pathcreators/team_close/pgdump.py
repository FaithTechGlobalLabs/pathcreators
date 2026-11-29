"""``pg_dump`` of one team database, and the check that a copy reads back (E13.S2).

The admin owns the database but not the team's tables (DATA-01), so the dump runs with
``--role <team role>``; the admin may act as the role because it created it (the same grant
the compaction uses). The copy is ``pg_dump``'s custom format (compressed), without owners or
privileges, so it restores into any Postgres: ``pg_restore --no-owner -d <url> copy.dump``.
``check_restorable`` runs ``pg_restore --list`` on a copy: it must be non-empty and list.

The admin's password goes to ``pg_dump`` in its environment (``PGPASSWORD``), never on its
command line. What ``pg_dump`` prints never reaches the console or the logs: only its exit
code and a short reason picked from a fixed list (it can name hosts, roles and data).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import structlog

from pathcreators.integrations.teams_database import TeamsDatabaseAdmin
from pathcreators.integrations.teams_database.admin import ident

log = structlog.get_logger(__name__)

REASONS = (
    ("password authentication failed", "the server refused the login"),
    ("no pg_hba.conf entry", "the server refused the connection"),
    ("could not connect", "the server couldn't be reached"),
    ("connection refused", "the server couldn't be reached"),
    ("timeout expired", "the server didn't answer in time"),
    ("permission denied", "a permission was missing"),
    ("does not exist", "the database or role doesn't exist"),
    ("server version mismatch", "pg_dump is older than the server"),
    ("ssl", "the TLS connection failed"),
    ("not a valid archive", "the copy isn't a valid archive"),
    ("input file appears to be a text format dump", "the copy isn't a valid archive"),
    ("input file is too short", "the copy is empty or cut short"),
)


class DumpError(RuntimeError):
    """``pg_dump`` or ``pg_restore`` failed; the message is safe to show."""


class DumpTooLargeError(DumpError):
    """The copy passed the size cap; ``pg_dump`` was stopped."""


@dataclass(frozen=True)
class DumpResult:
    bytes: int
    sha256: str


def scrubbed_reason(stderr: bytes) -> str:
    """A short, fixed reason for what went wrong; never the tool's own words."""
    text = stderr.decode(errors="replace").lower()
    return next((reason for needle, reason in REASONS if needle in text), "unknown error")


def libpq_target(admin_url: str, database: str) -> tuple[str, dict[str, str]]:
    """The admin URL as a libpq URI for ``database`` without the password, and the
    environment that carries it."""
    parts = urlsplit(admin_url)
    scheme = parts.scheme.split("+", 1)[0]
    if scheme not in ("postgresql", "postgres"):
        raise DumpError("the teams database admin URL must start with postgresql://")
    password = unquote(parts.password) if parts.password else None
    user = quote(unquote(parts.username or ""), safe="")
    host = parts.hostname or "localhost"
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{user}@{host}" if user else host
    if parts.port:
        netloc += f":{parts.port}"
    query = urlencode(dict(parse_qsl(parts.query)))
    uri = urlunsplit(("postgresql", netloc, f"/{quote(database, safe='')}", query, ""))
    env = {"PGPASSWORD": password} if password else {}
    return uri, env


async def allow_admin_as(admin: TeamsDatabaseAdmin, role: str) -> None:
    async with admin.connect() as conn:
        await conn.execute(f"GRANT {ident(role)} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


async def _kill(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
        await proc.wait()


async def _run(
    args: list[str],
    env: dict[str, str],
    limit_seconds: float,
    tool: str,
    *,
    output: Path | None = None,
    max_bytes: int | None = None,
) -> None:
    """Run ``tool``; stop it on timeout, on cancellation, or (``output``/``max_bytes``) as soon
    as what it writes passes the size cap."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE, env=env
        )
    except FileNotFoundError:
        raise DumpError(f"{tool} isn't installed where the worker runs.") from None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit_seconds
    communicate = asyncio.ensure_future(proc.communicate())
    try:
        while True:
            done, _ = await asyncio.wait({communicate}, timeout=0.5)
            if done:
                _, stderr = communicate.result()
                break
            if loop.time() > deadline:
                raise DumpError(f"{tool} took longer than {limit_seconds:.0f} seconds.")
            if output is not None and max_bytes is not None and _size(output) > max_bytes:
                raise DumpTooLargeError(
                    f"The database copy passed the {max_bytes // (1024 * 1024)} MB limit."
                )
    except BaseException:  # timeout, size cap, cancellation: never leave it running
        await _kill(proc)
        communicate.cancel()
        raise
    if proc.returncode != 0:
        reason = scrubbed_reason(stderr)
        log.warning("team_close.tool_failed", tool=tool, code=proc.returncode, reason=reason)
        raise DumpError(f"{tool} failed (exit code {proc.returncode}): {reason}.")


async def dump_database(
    *,
    admin_url: str,
    database: str,
    role: str,
    target: Path,
    pg_dump: str = "pg_dump",
    limit_seconds: float = 240.0,
    max_bytes: int | None = None,
) -> DumpResult:
    uri, secret_env = libpq_target(admin_url, database)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PGCONNECT_TIMEOUT": "15",
        "PGAPPNAME": "pathcreators-close-dump",
        **secret_env,
    }
    await _run(
        [
            pg_dump,
            "--dbname",
            uri,
            "--role",
            role,
            "--no-owner",
            "--no-privileges",
            "--format",
            "custom",
            "--file",
            str(target),
        ],
        env,
        limit_seconds,
        "pg_dump",
        output=target,
        max_bytes=max_bytes,
    )
    return await asyncio.to_thread(measure, target)


async def check_restorable(path: Path, *, pg_restore: str = "pg_restore") -> None:
    """The copy is non-empty and ``pg_restore --list`` reads it. Raises ``DumpError``."""
    if not await asyncio.to_thread(_non_empty, path):
        raise DumpError("The database copy is empty.")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    await _run([pg_restore, "--list", str(path)], env, 120.0, "pg_restore")


def _non_empty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def measure(target: Path) -> DumpResult:
    digest = hashlib.sha256()
    with target.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return DumpResult(bytes=target.stat().st_size, sha256=digest.hexdigest())
