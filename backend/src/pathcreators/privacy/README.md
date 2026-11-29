# Personal data: retention, export and deletion (E14.S5, NFR-11)

Feature folder, no shared zone. Members download their data or delete their account (pseudonymising what must stay) from their
account page;
admins do the same for anyone with `python -m pathcreators.privacy`; the worker deletes data
whose retention period has passed.

## Retention

The worker's `privacy.retention` job runs every scheduled policy hourly
(`PATHCREATORS_PRIVACY_RETENTION_INTERVAL_SECONDS`). Each policy runs in its own transaction and,
when it removed something, writes `privacy.retention_applied` to the audit log (policy name and
count, never what was removed).

NFR-11 says retention periods are "TBD with FaithTech". Until they decide, the defaults follow
the requirements: intake data is used "only for event preparation and repo access" (NFR-11), and
the close policy (D-10) keeps the repository transfer offer and the team database for 30 days.

| Policy | What goes | Default | Setting (`PATHCREATORS_PRIVACY_…`) |
| --- | --- | --- | --- |
| `intake.needs` | support needs (the sensitive intake answer) | when the event ends | `INTAKE_NEEDS_DAYS=0` |
| `intake.answers` | the whole intake, GitHub username and id included, and the reminder log | 30 days after the event ends | `INTAKE_DAYS=30` |
| `teams.email_invites` | email invites and the address each went to | 30 days after used, revoked or expired | `EMAIL_INVITE_DAYS=30` |
| `outbox.events` | handled domain events (payloads hold user ids) and their delivery rows | 30 days after handling; failed ones after 90 | `OUTBOX_DAYS=30`, `OUTBOX_FAILED_DAYS=90` |
| `github.webhook_deliveries` | GitHub delivery ids kept to ignore redeliveries | 30 days | `WEBHOOK_DELIVERY_DAYS=30` |
| `github.stuck_removals` | the GitHub login on an invitation row GitHub keeps refusing to remove (the row is flagged: `last_error` asks an org owner to remove the account by hand, and a `privacy.github_removal_stuck` warning is logged) | 7 days after the last refusal | `GITHUB_REMOVAL_DAYS=7` |
| `audit.erased_details` | GitHub ids or logins that background work wrote into audit entries about a deleted account | every run | — |
| `auth.sessions` | expired sessions, sign-in emails older than a day | hourly, by the existing `auth.purge_expired` job (reused, not scheduled twice) | `PATHCREATORS_JOBS_AUTH_PURGE_SECONDS` |

Deletes run `BATCH` (1000) rows per statement inside the policy's transaction, so a large
backlog never becomes one huge statement.

Not covered here: usage records (E06.S3 registers its own policy, below), team repositories,
apps and databases (the close policy, E13), the audit log (kept: see below), the job queue
(`jobs.cleanup` forgets succeeded jobs after a day).

```sh
python -m pathcreators.privacy policies               # what goes, and when
python -m pathcreators.privacy retention --dry-run    # how many rows each policy would remove
python -m pathcreators.privacy retention [--policy intake.needs]
```

## Adding a policy, an export section or an erase step (extension point)

One private file, `<feature>/personal_data.py`, anywhere under `backend/src/pathcreators/`.
Every module with that name is imported by `load_personal_data()` (the job, the API and the CLI
call it). For the usage records E06.S3 is building (or E13's close-time clean-up):

```python
# backend/src/pathcreators/gateway/metering/personal_data.py
from pathcreators.privacy import personal_data_source, retention_policy


@retention_policy(
    "usage.records",
    description="Per-request usage rows are deleted 90 days after the event ends "
    "(PATHCREATORS_METERING_USAGE_RETENTION_DAYS).",
)
async def usage_retention(db: AsyncSession, now: datetime) -> int:
    days = get_settings(MeteringSettings).metering_usage_retention_days
    result = await db.execute(delete(UsageRow).where(...).returning(UsageRow.id))
    return len(result.all())  # don't commit: the runner does (or rolls back for --dry-run)


async def export_usage(db: AsyncSession, user_id: uuid.UUID) -> object:
    return [...]  # JSON-like; shown under "other" -> "usage" in the member's export


personal_data_source("usage", export=export_usage)
```

* A policy must be idempotent and must not commit. `scheduled=False` keeps it out of the
  hourly job (the CLI still runs it); `dry_run_safe=False` if it commits by itself.
* Account deletion deletes the `users` row, so a table with a foreign key to `users.id`
  already follows its `ON DELETE`: `CASCADE` deletes the person's rows, `SET NULL` keeps them
  without the person (right for usage that still counts towards a team's spend). Only data
  keyed on the person *without* such a key needs `erase=` (it runs inside the deletion's
  transaction and must not commit).

## Export

`POST /api/privacy/me/export` (the account page's **Download my data**), or
`python -m pathcreators.privacy export --email … --out file.json` (written `0600`; `--out -`
for stdout). One JSON document, format `pathcreators.personal-data/1`: account, sign-in
identities, granted roles, sessions (never a token), memberships, intake answers (support
needs included: the member's own words), the GitHub link (intake username and id, repository
invitations), builder sign-ins (device names, never a token), reminders, email invites to the
member's addresses, audit entries by or about the member, and sections added by features.
Audited as `account.exported` (sections listed, no content).

* **Nobody else's id.** In audit entries, who acted, a `user` target and every person key in
  `details` (`user_id`, `*_user_id`, `*_user_ids`, `actor`, at any depth) read `you` or
  `another member`. GitHub ids under `github_*` keys are left alone (they are not user ids).
* **Cost.** "Entries by or about me" is three index lookups: `actor_user_id` (index
  `ix_audit_events_actor_user_id`), the target index, and containment on the GIN index over
  `details` (`ix_audit_events_details_path`) for the known person keys (`PERSON_KEYS`,
  `PERSON_LIST_KEYS` in `export.py`; a feature that audits a new person key adds it there).
  Exports are limited to `PATHCREATORS_PRIVACY_EXPORT_LIMIT_PER_HOUR` (3) per member an hour,
  with the auth rate limiter (Redis in the stack).

## Deletion

On the account page, **Delete my account** emails a fresh 6-digit code to the member's address
(`POST /api/privacy/me/deletion/code`, the sign-in email of ADR-006 and its rate limits) and
deletes with it (`POST /api/privacy/me/deletion` with `code`): an unattended open browser isn't
enough. Admins: `python -m pathcreators.privacy delete --email … --yes`. `GET
/api/privacy/me/deletion` (or `check --email`) says whether it can happen now.

**Guards.** Refused, with what to do first, for someone who:

* has a granted role (admin, event manager): another admin removes the role first, so there
  is always someone in charge and an event never loses its manager silently. The database
  checks this again (`privacy_begin_erasure`), including the audit history: a role granted and
  never revoked there blocks too;
* leads a team that has other members, before the event ends: hand leadership over on the team
  page;
* is the only member of a team whose event hasn't started: withdraw the team, so its resources
  follow the normal withdrawal.

**What happens** (`erasure.py`, one transaction):

1. `privacy_begin_erasure(user)` marks the transaction as deleting this account.
2. The member leaves every team through the teams feature's own leave path: audited,
   `team.member_left` emitted, so builder tokens are revoked and repository access is taken
   away on GitHub by the existing subscribers and sync. After the event has started that path
   refuses members, so the same audit action and domain event are written directly. The intake
   goes with the membership.
3. Email invites and sign-in emails to the member's addresses are deleted; handled domain
   events naming them are deleted; waiting ones are rewritten to name the pseudonym (below),
   with GitHub ids nulled, so their subscribers still act.
4. `account.deleted` is audited (counts only).
5. A placeholder user, **"Deleted account"**, is created with a fresh random id, the
   *pseudonym*, an address that can't receive mail, no identity, disabled. A team's
   `leader_user_id` (a `RESTRICT` key: the team records who led it) and repository invitations
   still being taken away on GitHub point at it. Then the `users` row is deleted and Postgres
   applies every other foreign key (sessions, identities, builder tokens, device approvals and
   reminders are deleted; "created by" columns become NULL).
6. The audit log is pseudonymised (below).

The browser's session ends with the account; the address can sign up again as a new, unrelated
account.

**In-flight requests.** A request that resolved its session just before the deletion committed
can still finish after it: a save that needs the membership (intake, builder flag) fails on
the missing row; one that only writes the audit log appends an entry with the *old* id, after
the rewrite. The hourly `audit.erased_details` policy doesn't catch that (it only knows
placeholders), so such an entry names an id nothing in the database maps to a person any more.
The window is one request long; closing it fully would need the session lookup to lock the
user row, which costs every request.

### Why the audit log is pseudonymised, not deleted

The audit log is the platform's accountability record (OPS-03, NFR-12): who approved or rejected
a team, who removed whom, who changed a quota. Deleting a person's entries would let anyone
erase what they did by deleting their account, and would break the history of everyone else
the entries are about. The log is also append-only by design: the app's database role can't
update or delete it (migration `14fda444b7f8`).

What the requirement needs is that the entries no longer identify the person. They never hold
names or addresses (`audit.record` strips them); they identify a person only through their
user id, and through GitHub ids in a few repository entries. So deletion replaces the id, not
the entries. Migration `0141565d72c4`, all functions `SECURITY DEFINER` owned by the schema
owner with `search_path = pg_catalog, pg_temp`:

* `privacy_begin_erasure(subject)` refuses a missing account or a role holder (now or in the
  audit history) and writes a mark carrying the transaction id to `privacy_erasure_marks`. The
  app role has no rights on that table, and a deferred trigger refuses to commit a transaction
  that leaves a mark behind.
* `privacy_pseudonymise_audit(subject, pseudonym)` refuses unless this transaction holds the
  subject's mark, the subject's `users` row is gone, this transaction audited `account.deleted`
  for the subject after the mark, the pseudonym is a placeholder with no identity and no role,
  and the pseudonym is new to the log. It then rewrites, in entries about the subject only:
  the user actor, a `user` target (never another target type), and the subject's id under
  person keys in `details` at any depth; GitHub ids and logins in those entries become
  `[removed]`. Nothing else changes. It consumes the mark and appends `audit.pseudonymised`.
* `privacy_scrub_erased_audit()` (the `audit.erased_details` policy) only replaces GitHub ids
  and logins in entries whose user actor or user target is a placeholder: what the repository
  sync records after the deletion.
* The append-only trigger allows an UPDATE only while one of those functions has set its
  transaction-local mode, and only if the new actor, target and details are exactly what that
  rule computes from the old row, with id, sequence, time, action, actor type and name, target
  type, event and team unchanged. The app role still can't UPDATE or DELETE the table.

Afterwards the entries say "Deleted account did X": the history is pseudonymised. Nothing in the
database links the pseudonym to the person: their `users` row, identities, sessions and intake
are gone and the old id appears nowhere
(`test_demo_export_then_delete_leaves_only_pseudonymised_records` searches every table, with
GitHub succeeding and with it refusing). `tests/db/test_privacy_audit_guard.py` holds the
attacks that must fail: pseudonymising a team's id, deleting a live user then pseudonymising,
an `account.deleted` from another transaction, a role holder, a mark left behind, forging a
mark, and trigger bypasses even by the owner. The remaining trade-off: code running as the app
role can still do a *complete* deletion of an ordinary account (it can delete users anyway),
which leaves `account.deleted` and `audit.pseudonymised` on the record; it can't touch a role
holder's history, a live account's, or anything that isn't a person reference.

### What remains after a deletion (pseudonymised, not erased)

* the placeholder row ("Deleted account", no address, disabled), referenced by the teams the
  person led after their event and by the pseudonymised audit entries;
* the pseudonymised audit entries;
* until the repository sync has taken the GitHub access away (within a minute, or retried with
  backoff if GitHub refuses), the repository invitation row with the GitHub id and login. The
  sync deletes it once access is gone; if GitHub keeps refusing, `github.stuck_removals` drops
  the login after 7 days and flags the row, and the numeric GitHub id stays until a person
  removes the access;
* the team project summary they may have written (team data), without who wrote it;
* outside this database: application logs (no addresses, user ids only, kept per the logging
  stack's retention) and database backups (kept per the backup policy; a restore must re-apply
  deletions made since the backup).

## Settings

See `settings.py` (`PATHCREATORS_PRIVACY_*`). Nothing here needs a secret.
