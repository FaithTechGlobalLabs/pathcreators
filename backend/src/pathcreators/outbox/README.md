# Domain events: outbox and subscribers (E05.S4)

Zone `be-outbox`. When something happens that other features react to (a team is approved,
rejected or withdrawn, someone leaves it...), the code that made the change writes a **domain
event** to the `outbox_events` table in the same transaction. A dispatcher then hands it to
every **subscriber** of its type. The change and its event commit together or not at all, so
no reaction is ever lost and none runs for a change that rolled back.

## Events today

Every `team.*` payload carries `team_id`, `event_id` and `team_status` (the team's status when
the event was written), and is ordered per team (aggregate `team:<team_id>`, see Ordering).

| Type | Emitted when | Extra payload (IDs only) | Consumers |
| --- | --- | --- | --- |
| `team.approved` | a manager approves, or the event auto-approves on registration | `previous_status`, `mode` (`manual`/`auto`), `decided_by_user_id`, `member_user_ids`, `builder_user_ids` | E06 (builder tokens, gateway quotas), E07 (namespace, database) |
| `team.rejected` | a manager rejects (also an approved team) | the same | E06, E07: take back what an approval gave |
| `team.withdrawn` | the leader withdraws the team | `previous_status`, `member_user_ids`, `builder_user_ids` (who was on it) | E06, E07: tear down per the close policy |
| `team.member_left` | a member leaves | `user_id`, `was_builder` | E06: revoke their builder token |
| `team.member_removed` | the leader removes a member | `user_id`, `was_builder` | E06: revoke their builder token |
| `team.builder_changed` | a member's builder flag changes | `user_id`, `is_builder` | E06: issue or revoke a builder token (only on an approved team) |

The member and builder lists are a snapshot at that moment, so a subscriber can grant or
revoke from the events alone. Membership events are emitted whatever the team's status;
check `team_status` (a builder change on a pending team grants nothing).

## Emitting

```python
from pathcreators import outbox

await outbox.emit(
    db,
    "team.approved",
    payload={"team_id": team.id, "event_id": team.event_id},
    aggregate=("team", team.id),
    event_id=team.event_id,
    team_id=team.id,
)
await db.commit()
background.add_task(outbox.after_commit, database)  # FastAPI BackgroundTasks
```

`emit` never commits or flushes. Payloads are IDs and values: no secrets, no addresses.
The teams feature wraps this as `domain/teams/decisions.emit_team_event`.

## Subscribing (extension point)

Add one private file, `<feature>/subscribers.py` (or a `subscribers/` package), anywhere under
`backend/src/pathcreators/`:

```python
from sqlalchemy.ext.asyncio import AsyncSession
from pathcreators.outbox import DomainEvent, subscriber


@subscriber("team.approved", "team.builder_changed", name="builder-tokens")
async def builder_tokens(db: AsyncSession, event: DomainEvent) -> None:
    team_id = event.payload["team_id"]  # then write with db; don't commit
```

Every module called `subscribers` is imported before the dispatcher runs; nothing central is
edited (a module that fails to import is logged with its traceback and stops dispatch, like a
broken router stops the API). The `name` is the subscriber's identity in
`outbox_deliveries`, so keep it stable; two subscribers with one name fail loudly.

**Subscribers must be `async` and must not block the event loop.** They run inside the API
process today (and the worker later): no `time.sleep`, no blocking HTTP or Kubernetes client
calls (use the async clients, or `asyncio.to_thread` for a library that has none). Each run
is limited to `PATHCREATORS_OUTBOX_SUBSCRIBER_TIMEOUT_SECONDS` (60); slower counts as a failure.

### Guarantees

- Each subscriber runs in **its own transaction**, committed together with its
  `outbox_deliveries` row. Database-only work therefore happens exactly once.
- Work outside the database (Kubernetes, GitHub, email) happens **at least once**: make it
  idempotent (create-if-missing, keyed by `team_id` / `user_id`).
- A failing subscriber rolls back alone and is retried with exponential backoff (5 s, 10 s,
  20 s ... at most an hour); subscribers that already succeeded are not run again. After
  `PATHCREATORS_OUTBOX_MAX_ATTEMPTS` (8) the event is marked `failed` and logged at error
  level (`outbox.failed`).
- `event.attempt` tells a subscriber whether this is a retry.
- Only a conflict on the delivery's own row (`uq_outbox_deliveries_event_subscriber`: another
  dispatcher or a replay got there first) counts as "already delivered", and then this run's
  writes are rolled back. Any other error from a subscriber, an `IntegrityError` from its own
  writes included, is a failure: retried, and in the end marked failed.

### Claiming and leases

A dispatcher handles **one event at a time**. It claims the event in a short transaction
(`FOR UPDATE SKIP LOCKED`), **counts the attempt**, sets a lease (`claimed_until` = the
subscribers' time limits plus 30 s) and commits, so **no row lock is held while subscribers
run**. It finishes the event in another short transaction, only if the lease is still its own.

- Two dispatchers (API pods, the worker) never run the same event at the same time, and a slow
  event never holds up other aggregates: the other dispatcher takes the next event.
- If a dispatcher dies mid-way (or a poison event crashes it), the attempt has already been
  counted; when the lease runs out the event is claimed again (`last_error` says the earlier
  attempt never finished), and after the last attempt it is marked `failed` without running.

### Ordering

Events with the same **aggregate** (`aggregate=("team", team.id)`) reach each subscriber **in
the order they were emitted**: an event is not claimed while an earlier event of its aggregate
is still waiting, retrying or running. So `team.approved` is always handled before a later
`team.rejected` of the same team, and a retrying `team.approved` holds that team's later
events back (other teams carry on).

- A **failed** event stops holding its aggregate back (otherwise one poison event would block
  the team for ever). Later events then run; when a person retries the failed one
  (`retry` below) it runs out of order, so a subscriber should still check current state when
  that matters.
- Events without an aggregate have no order.

## Dispatch: the worker (E05.S3), or in process without one

`outbox.after_commit(database)` runs the current **dispatch trigger**. Until the job runner
lands, the trigger is `run_in_process`: it drains the outbox in the API process after the
response is sent, then keeps **one retry timer** for the earliest event due later (backoff or
lease end). The timer re-arms itself after each run, an earlier retry replaces a later one,
and it is cancelled at shutdown. The API also **drains once at start-up**
(`pathcreators/outbox/lifespan.py`, plugged in by `pathcreators/api/outbox.py`), so events left
behind by a process that died are not stranded.

**The worker owns dispatch wherever it runs** (E05.S3; see `pathcreators/jobs/README.md`):
`api/jobs.py` sets the trigger to queue the `outbox.dispatch` job when
`PATHCREATORS_JOBS_OUTBOX_VIA_WORKER=true`, the job drains and re-queues itself for the next
retry, and a periodic sweep runs every minute. The hook it uses, from its own module:

```python
from pathcreators.outbox import dispatch_due, set_dispatch_trigger


async def dispatch_outbox() -> None:  # registered as a JobRunner job, and periodic (1 min)
    await dispatch_due(database)


async def enqueue(database) -> None:  # after a commit: defer the job instead of draining
    await job_runner.defer("outbox.dispatch")


set_dispatch_trigger(enqueue)
```

Then set `PATHCREATORS_OUTBOX_IN_PROCESS_RETRY=false` (and, if the worker drains at its own
start, `PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP=false`) in the API. `dispatch_due` is the whole
algorithm and stays the same; several workers can run it at once.

## By hand

```
python -m pathcreators.outbox list [--type team.approved] [--limit 20]
python -m pathcreators.outbox dispatch
python -m pathcreators.outbox retry <outbox-id>
python -m pathcreators.outbox replay --type team.approved --since 2026-12-01 --subscriber NAME
```

- `list`: the newest events as JSON lines: state (`waiting`, `running`, `retrying`,
  `dispatched`, `failed`), attempts, payload, aggregate, who handled it, last error. It is the
  "job log" for the E05.S4 demo. The API also logs `outbox.dispatched` for each event.
- `dispatch`: dispatch everything due now.
- `retry`: give a failed event a fresh set of attempts.
- `replay` (**backfill**): a subscriber added after events were dispatched never saw them. This
  runs it for every event of that type since the date (UTC if no zone) that it hasn't handled,
  oldest first. Only events the dispatcher has finished with (dispatched or failed) are
  replayed; waiting ones reach it normally. Deliveries are recorded, so it is safe to run
  again. If an event fails, later events of the same aggregate are skipped and the command
  exits 1; fix the cause and run it again.

## Settings

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `PATHCREATORS_OUTBOX_MAX_ATTEMPTS` | 8 | attempts before an event is marked failed |
| `PATHCREATORS_OUTBOX_RETRY_BASE_SECONDS` | 5 | first retry delay; doubles, at most an hour |
| `PATHCREATORS_OUTBOX_BATCH_SIZE` | 50 | events one `dispatch_due` call claims at most |
| `PATHCREATORS_OUTBOX_SUBSCRIBER_TIMEOUT_SECONDS` | 60 | one subscriber's time limit |
| `PATHCREATORS_OUTBOX_IN_PROCESS_RETRY` | true | the in-process dispatcher keeps a retry timer |
| `PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP` | true | the API drains the outbox once when it starts |

## Logs

`outbox.subscriber_failed` (warning) and `outbox.dispatch_error` / `outbox.replay_failed`
carry the full traceback but never the payload; `last_error` in the table keeps the
exception type and message only. Subscribers should not put personal data in exception
messages.

Rows are kept after dispatch (they are the log). A retention job can delete old dispatched
rows once the job runner exists; deliveries cascade.
