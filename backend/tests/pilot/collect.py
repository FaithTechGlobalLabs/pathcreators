"""Run the pilot's metric collectors against any PathCreators database and write the results.

    cd backend
    uv run python -m tests.pilot.collect --event <event id> --run t2-2026-12-03 \\
        --database-url-file ../.secrets/database_migrations_url \\
        --timeline ../docs/pilot/results/t2-2026-12-03.timeline.json \\
        --out ../docs/pilot/results

The database URL is read from a file (never a command-line value, which would land in shell
history and ``ps``) and must be the owner's or a read-only role's: the collectors only read.
For local staging, port-forward the platform database first (``docs/pilot/harness.md`` §5).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.pilot.metrics import collect
from tests.pilot.report import write
from tests.pilot.timeline import Timeline


async def _run(args: argparse.Namespace, url: str, timeline: Timeline | None) -> int:
    as_of = datetime.fromisoformat(args.as_of) if args.as_of else None
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as db:
            await db.connection(execution_options={"postgresql_readonly": True})
            results = await collect(db, uuid.UUID(args.event), timeline, as_of=as_of)
    finally:
        await engine.dispose()
    json_path, md_path = write(Path(args.out), args.run, results, timeline)
    for r in results:
        sys.stdout.write(f"{r.id:5} {r.verdict:8} {r.display}\n")
    sys.stdout.write(f"Wrote {json_path} and {md_path}\n")
    return 1 if any(r.passed is False for r in results) else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.pilot.collect", description=__doc__)
    parser.add_argument("--event", required=True, help="the pilot event's id")
    parser.add_argument("--run", required=True, help="run id, e.g. t2-2026-12-03")
    parser.add_argument("--database-url-file", required=True)
    parser.add_argument("--timeline", help="the run's timeline JSON (client-side observations)")
    parser.add_argument("--as-of", help="judge close-policy steps due by this ISO time")
    parser.add_argument("--out", default="../docs/pilot/results")
    args = parser.parse_args(argv)
    url = Path(args.database_url_file).read_text().strip()
    timeline = Timeline.load(Path(args.timeline)) if args.timeline else None
    return asyncio.run(_run(args, url, timeline))


if __name__ == "__main__":
    sys.exit(main())
