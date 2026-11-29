"""Durable domain events: a transactional outbox and a subscriber registry (E05.S4).

Emit an event in the same transaction as the change it describes, then ask for dispatch::

    from pathcreators import outbox

    await outbox.emit(db, "team.approved", payload={"team_id": team.id, ...},
                      event_id=team.event_id, team_id=team.id)
    await db.commit()
    background.add_task(outbox.after_commit, database)

React to one from your own feature, with one private file (``<feature>/subscribers.py``)::

    @outbox.subscriber("team.approved", name="provision-namespace")
    async def provision(db: AsyncSession, event: outbox.DomainEvent) -> None: ...

See ``README.md`` for the delivery guarantees and the job-runner hook.
"""

from pathcreators.outbox.dispatcher import (
    DispatchReport,
    DispatchTrigger,
    after_commit,
    cancel_scheduled_retry,
    dispatch_due,
    drain,
    run_in_process,
    set_dispatch_trigger,
    stop_scheduled_retry,
)
from pathcreators.outbox.registry import (
    DomainEvent,
    DuplicateSubscriberError,
    Subscriber,
    load_subscribers,
    register_subscriber,
    subscriber,
    subscriber_registry,
    unregister_subscriber,
)
from pathcreators.outbox.service import emit

__all__ = [
    "DispatchReport",
    "DispatchTrigger",
    "DomainEvent",
    "DuplicateSubscriberError",
    "Subscriber",
    "after_commit",
    "cancel_scheduled_retry",
    "dispatch_due",
    "drain",
    "emit",
    "load_subscribers",
    "register_subscriber",
    "run_in_process",
    "set_dispatch_trigger",
    "stop_scheduled_retry",
    "subscriber",
    "subscriber_registry",
    "unregister_subscriber",
]
