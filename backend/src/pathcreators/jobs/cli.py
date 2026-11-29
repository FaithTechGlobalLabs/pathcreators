"""``python -m pathcreators.jobs``: the worker, and a few commands for people.

::

    python -m pathcreators.jobs                    run the worker (the container's "worker" role)
    python -m pathcreators.jobs list               the jobs the worker knows, with schedules
    python -m pathcreators.jobs defer NAME [--payload JSON]
                                                   queue a job for the worker
    python -m pathcreators.jobs run NAME [--payload JSON]
                                                   run a job here and now, without the queue

``defer`` needs a running worker to pick it up; ``run`` does the work in this process (the
same code, no retries), for a one-off or when no worker runs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Any

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.jobs.registry import JobContext, install_jobs, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner, UnknownJobError
from pathcreators.jobs.settings import JobsSettings
from pathcreators.jobs.worker import build_runner
from pathcreators.jobs.worker import main as worker_main
from pathcreators.observability.logging import configure_logging
from pathcreators.settings import Settings, get_settings


def _payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise SystemExit("--payload must be a JSON object")
    return value


async def _with_runner(command: str, name: str | None, payload: dict[str, Any]) -> int:
    db_settings = get_settings(DatabaseSettings)
    database = Database.from_settings(db_settings)
    if database is None or db_settings.database_url is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    runner: ProcrastinateRunner = build_runner(
        db_settings.database_url.get_secret_value(), get_settings(JobsSettings)
    )
    load_jobs()
    install_jobs(runner, JobContext(database, runner))
    try:
        if command == "list":
            for job in runner.registered():
                every = f"every {job.every:g}s" if job.every else "on demand"
                retry = f"up to {job.retry.max_attempts} runs" if job.retry else "no retry"
                sys.stdout.write(f"{job.name}\t{every}\t{retry}\n")
            return 0
        assert name is not None  # noqa: S101 - argparse requires it for defer/run
        await runner.open()
        if command == "defer":
            await runner.defer(name, payload)
            sys.stdout.write(f"Queued {name}. A running worker picks it up.\n")
        else:
            await runner.run_now(name, payload)
            sys.stdout.write(f"Ran {name}.\n")
        return 0
    except UnknownJobError:
        sys.stdout.write(
            f"There is no job called {name!r}. See: python -m pathcreators.jobs list\n"
        )
        return 2
    finally:
        await runner.close()
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.jobs")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("worker", help="run the worker (the default)")
    sub.add_parser("list", help="list the jobs the worker knows")
    for command, text in (("defer", "queue a job for the worker"), ("run", "run a job now")):
        p = sub.add_parser(command, help=text)
        p.add_argument("name")
        p.add_argument("--payload", help="a JSON object")
    args = parser.parse_args(argv)
    if args.command in (None, "worker"):
        return worker_main()
    core = get_settings(Settings)
    configure_logging(core.log_level, json=core.json_logs)
    return asyncio.run(
        _with_runner(
            args.command, getattr(args, "name", None), _payload(getattr(args, "payload", None))
        )
    )
