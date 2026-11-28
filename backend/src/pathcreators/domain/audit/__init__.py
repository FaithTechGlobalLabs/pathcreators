"""The audit log (zone be-audit, OPS-03, NFR-12): who did what, when, and to what.

Other features only call it::

    from pathcreators.domain import audit

    await audit.record(db, actor=audit.Actor.user(user.user_id), action="event.updated",
                       target_type="event", target_id=event.id, event_id=event.id,
                       details={"changed": {...}})

See ``service.py`` for the rules (append-only, never commits, IDs not people) and
``README.md`` for the read API.
"""

from pathcreators.domain.audit.service import Actor, clean_details, list_entries, record

__all__ = ["Actor", "clean_details", "list_entries", "record"]
