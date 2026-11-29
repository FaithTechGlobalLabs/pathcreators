"""A worker for ``test_jobs_runner.py::test_a_job_left_by_a_killed_worker_is_retried``: runs
``test.stall`` (which signals, then hangs) until the test kills this process with SIGKILL.

    python -m tests.db._stall_worker <database url> <marker file>
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from pathcreators.jobs.runner import ProcrastinateRunner


async def main(url: str, marker: Path) -> None:
    runner = ProcrastinateRunner.for_database(url, application_name="stall-worker", pool_size=3)

    async def stall(payload: dict[str, Any]) -> None:
        await asyncio.to_thread(marker.write_text, "running")
        await asyncio.sleep(3600)

    runner.register("test.stall", stall)
    await runner.start()
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2])))
