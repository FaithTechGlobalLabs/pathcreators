# Audit log (OPS-03, NFR-12)

Who did what, when, and to what, including system actions. Zone `be-audit`: other code only
calls it.

## Writing an entry

```python
from pathcreators.domain import audit

await audit.record(
    db,
    actor=audit.Actor.user(principal.user_id),  # or audit.Actor.system("reconciler")
    action="team.approved",  # dotted, past tense
    target_type="team",
    target_id=team.id,
    event_id=team.event_id,  # so managers can filter by event
    team_id=team.id,  # ... and by team
    details={"previous_status": "pending"},  # IDs and values, never people
)
await db.commit()
```

- `record` adds the entry to your transaction and never commits, so the entry and the change
  it describes land together or not at all.
- **Details hold IDs, not people.** Keys that name a secret (`password`, `token`, `api_key`,
  `cookie`, `email`...) are replaced with `[removed]`, and email addresses inside any text with
  `[email removed]`; a warning (`audit.details_removed`) names the key, never the value. Text
  is cut at 500 characters and details at 16 KB.
- A malformed `action`, `target_type` or actor raises `ValueError`: a bug, caught by tests.

Written today: `event.created`, `event.updated` (with `changed: {field: {from, to}}`),
`role.granted` and `role.revoked` (by the user who granted, or the system actor
`admin-command` for the bootstrap command).

## Append-only

The table has triggers that refuse `UPDATE`, `DELETE` and `TRUNCATE`, and no foreign keys, so
entries outlive the users, events and teams they mention. The app's database role has only
`SELECT` and `INSERT` on it and owns nothing, so it can't disable the triggers either (the
schema owner runs migrations through `database_migrations_url`). Deleting an event writes a
`role.revoked` entry (system actor `event-delete`) for each grant the delete cascades to.
Downgrading the migration refuses while the table holds rows. A retention job (NFR-11, periods
still to agree) must run as a migration, or as the table owner with the triggers disabled
for that one transaction.

## Reading

| Endpoint | Who | Filters |
| --- | --- | --- |
| `GET /api/audit` | FaithTech admins | `event_id`, `team_id`, `action`, `target_type`, `target_id` |
| `GET /api/events/{event_id}/audit` | admins and that event's managers | `team_id` |

Both return newest first, `limit` (1 to 200, default 50) per page, and `next_before` to pass as
`before` for the next page. The actor's display name is looked up at read time; it is not
stored. The console screen comes with E12.
