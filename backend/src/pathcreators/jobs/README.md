# Background jobs and the worker (E05.S3)

Zone `be-jobs`. One worker process runs every background job on
[Procrastinate](https://procrastinate.readthedocs.io/) (implementation-plan §3.2): jobs are
rows in Postgres, so there is no extra broker, and a job queued in the same database as a
change can't get lost.

```
python -m pathcreators.jobs                      # the worker (container role "worker")
python -m pathcreators.jobs list                 # jobs, schedules, retries
python -m pathcreators.jobs defer intake.reminders [--payload '{"event_id": "…"}']
python -m pathcreators.jobs run auth.purge_expired   # here and now, no queue, no retry
just backend::worker                             # the worker against your local stack
```

## Adding a job (extension point)

One private file, `<feature>/jobs.py`, anywhere under `backend/src/pathcreators/`:

```python
from pathcreators.jobs import JobContext, Retry, job


@job("intake.reminders", every=3600, retry=Retry(max_attempts=5, base_seconds=60))
async def send_reminders(ctx: JobContext, payload: dict[str, Any]) -> None:
    async with ctx.database.session() as db:
        ...
```

- `every` (seconds) also runs it on a schedule. It must divide a minute, an hour or a day
  (Procrastinate schedules with cron); anything else stops the worker at start-up.
- `retry`: a failed run is retried after `base * 2^(run-1)` seconds, capped at `max_seconds`,
  up to `max_attempts` runs in all. Without it a failure is logged and dropped.
- `timeout` (default `PATHCREATORS_JOBS_TIMEOUT_SECONDS`, 1200): a longer run fails.
- **Make it idempotent.** A run can repeat (a retry after a crash part-way through). Key
  side effects on something stable and check first (see `domain/intake_summary/models.py`).
- `async` only, and never block the event loop.
- Queue a run from code with `await ctx.runner.defer("name", {...}, lock=..., run_at=...)`:
  `lock` keeps one waiting job per lock (a second defer moves it to the earlier time) and
  never runs two with that lock at once.

## What the worker runs

| Job | Schedule | Retries | What |
| --- | --- | --- | --- |
| `outbox.dispatch` | after each commit that emitted events, and every 60 s | 6, from 5 s | drains the domain-event outbox (below) |
| `auth.purge_expired` | hourly | 3 | deletes expired sessions and old sign-in emails |
| `jobs.cleanup` | hourly | 3 | forgets succeeded jobs after a day; failed ones stay as the job log |
| `jobs.retry_stalled` | every minute, and at worker start-up | none (no lock either) | frees jobs a dead worker left in `doing` (below) |
| `intake.reminders` | hourly | 5, from 60 s | INT-05 reminders (`domain/intake_summary`) |
| `orchestrator.reconcile_team` | queued per team | none (the orchestrator keeps its own per-part attempts, PROV-02) | builds or removes a team's namespace and database |
| `orchestrator.sweep` | every 60 s | none | re-queues anything due |
| `teams_database.size_check` (and other reconciler jobs) | per reconciler (5 min) | none | the teams-DB size check (DATA-03) |

The orchestrator runs only when `PATHCREATORS_ORCHESTRATOR_ENABLED=true`, which is set on the
worker alone: it holds the cluster ServiceAccount and the teams-database admin credentials. It
is hosted with `start_orchestrator(database, runner, settings)` on the worker's runner.

## Shutdown, crashes and stalled jobs

- **SIGTERM** (a rollout): the worker stops fetching and gives running jobs
  `PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS` (20), then cancels them. A cancelled job that
  retries is retried; one that doesn't is marked aborted and its work is picked up again (the
  orchestrator's sweep re-derives every team's due work from the database). The chart gives
  the worker `terminationGracePeriodSeconds: 45`, longer than the grace, so this always
  happens before the kubelet's SIGKILL. **Every job must therefore be safe to cut off and run
  again from the start**: the orchestrator counts each part's attempts and re-checks state,
  the outbox has leases and per-subscriber deliveries, the reminders claim each email.
- **A worker that dies without stopping** (OOM, a lost node, SIGKILL) leaves its job in
  `doing`, and the job's lock would block every later job with that lock (a team's
  provisioning, the sweep, outbox dispatch). Procrastinate 3.12 detects these by
  **heartbeat**, not by how long a job has run: every worker writes one every 10 s, and a job
  is *stalled* when its worker's heartbeat is older than 60 s, or its worker row is gone (a
  starting worker deletes workers silent that long). `jobs.retry_stalled` puts stalled jobs
  back to `todo`, which frees the lock; if a newer job with the same lock already waits to do
  the same work, the stalled one is closed instead. A long-running healthy job is never
  touched: its worker keeps beating. So after a crash a job resumes within about a minute.

## The outbox hand-over

The outbox (`pathcreators/outbox`) stays the domain-event mechanism. The worker owns dispatch:

1. After a commit that emitted events, the API's trigger (`api/jobs.py`, set when
   `PATHCREATORS_JOBS_OUTBOX_VIA_WORKER=true`) queues `outbox.dispatch` with a queueing lock.
   The insert NOTIFYs the worker, which picks it up at once.
2. A run drains everything due and queues itself again for the earliest retry, so a backoff
   is honoured to the second; the 60 s sweep catches anything else.
3. The worker drains once when it starts.

Wherever a worker runs, set on the **API**: `PATHCREATORS_JOBS_OUTBOX_VIA_WORKER=true`,
`PATHCREATORS_OUTBOX_IN_PROCESS_RETRY=false`, `PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP=false`.
The chart does. With `just up` and no worker, leave them unset: the API dispatches in process
as before.

## Observability

- `pathcreators_job_runs_total{job_name,outcome}`, `pathcreators_job_duration_seconds`,
  `pathcreators_job_last_success_timestamp_seconds` for every run; every registered job is
  declared at 0 at start-up. `PathCreatorsJobFailing` fires on 3 failures in 15 minutes.
- `pathcreators_job_queue_depth{queue}`: jobs due and waiting, every 15 s.
- Metrics on `PATHCREATORS_METRICS_PORT` (9100 in the chart), Sentry with
  `component=worker`, `/healthz` on `PORT` (200 while the job loop runs, 503 once it stops;
  on the pod IP in a cluster, on 127.0.0.1 elsewhere).
- `jobs.stalled_retried` (warning) for each job freed from a dead worker.

## Chart notes

- The worker's egress to the Kubernetes API is found with Helm's `lookup` (the
  `default/kubernetes` Service and its EndpointSlices) at `helm install/upgrade` time.
  `helm template`, `--dry-run` and GitOps tools (Argo CD, Flux) get nothing back, so the rule
  would be missing: set `worker.egress.kubernetesApi.autodetect: false` and list the
  addresses in `worker.egress.kubernetesApi.cidrs`.
- Logs: `jobs.retrying` (warning), `jobs.gave_up` (error), Procrastinate's own job lines.

## The queue's tables

Procrastinate's schema is created by migration `b3d1f0a7c2e4` in its own Postgres schema,
`procrastinate`, from a copy of the library's `schema.sql` for 3.12.0
(`db/migrations/versions/procrastinate_3_12_0_schema.sql`). The app's models stay in
`public`. **Upgrading Procrastinate** is a migration of its own: apply the library's
`sql/migrations/*.sql` for the versions in between with `search_path` set to `procrastinate`,
then re-pin the functions' `search_path` as `b3d1f0a7c2e4` does.

To look at the queue: `SELECT id, task_name, status, attempts, scheduled_at FROM
procrastinate.procrastinate_jobs ORDER BY id DESC LIMIT 20;`

## Settings

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `PATHCREATORS_JOBS_OUTBOX_VIA_WORKER` | false | the API queues outbox dispatch for the worker |
| `PATHCREATORS_JOBS_CONCURRENCY` | 8 | jobs one worker runs at once |
| `PATHCREATORS_JOBS_TIMEOUT_SECONDS` | 1200 | default time limit of a run |
| `PATHCREATORS_JOBS_OUTBOX_DISPATCH_SECONDS` | 60 | outbox sweep interval |
| `PATHCREATORS_JOBS_AUTH_PURGE_SECONDS` | 3600 | session purge interval |
| `PATHCREATORS_JOBS_HEALTH_PORT` | `$PORT` or 8000 | `/healthz` port |
| `PATHCREATORS_JOBS_HEALTH_HOST` | 0.0.0.0 in a cluster, else 127.0.0.1 | address `/healthz` binds |
| `PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS` | 20 | running jobs' time after SIGTERM |
| `PATHCREATORS_JOBS_POOL_SIZE` | 10 | Postgres connections of the worker's queue client |
