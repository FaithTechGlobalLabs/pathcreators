# Who is coming: intake summary and reminders (E05.S3)

## Summary (INT-04)

`GET /api/intake-summary/events/{event_id}` and `GET /api/intake-summary/teams/{team_id}`, for
the event's managers and admins (`api/intake_summary.py`). Per event and per team:

- builders vs participants, intake status (done, started, not started);
- skill mix, roles, device family (macOS, Windows, Linux, ChromeOS, tablet, none, not sure)
  and device support (supported, unsupported, can't promise);
- GitHub usernames: verified, unverified, and builders with none;
- **flagged members**, by display name, with why: `github_missing`, `github_unverified`,
  `device_unsupported`, `device_unknown`, `intake_incomplete` (plus the missing fields);
- when the next reminder goes out.

Teams still taking part count (pending, approved, rejected); withdrawn teams don't. The rules
are the intake's own (`domain/intake/service.py`). Never in the answer: support needs, email
addresses, GitHub usernames.

The console shows it as its first screen (`frontend/src/features/console/overview/`).

## Reminders (INT-05)

The `intake.reminders` job (`jobs.py`) runs hourly on the worker. For each event that starts
within the largest reminder window, the reminder due is the latest one whose moment has passed
(`[7, 2]` by default: the 7-day one from T-7, the 2-day one from T-2). Everyone on a team
still taking part whose intake is incomplete, or whose GitHub username isn't confirmed, gets
one email (`email_templates/intake_reminder.*`) that leads with a missing or unconfirmed
username and links straight to that step.

- **Never twice**: each email is claimed in `intake_reminders` (unique per event, person and
  reminder) before it is sent; see `models.py`.
- A missed reminder is sent late; an older one is never sent once a newer one is due.
- A failed email releases its claim and fails the job, which the worker retries with backoff.
- Each one is audited (`intake.reminder_sent`, actor `system:reminders`; details: which
  reminder, the missing fields, the GitHub state; no addresses).

Send now: `python -m pathcreators.jobs defer intake.reminders` (a running worker picks it up),
or `python -m pathcreators.jobs run intake.reminders` (in this process).

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `PATHCREATORS_INTAKE_REMINDERS_ENABLED` | true | send reminders at all |
| `PATHCREATORS_INTAKE_REMINDER_DAYS_BEFORE` | `[7, 2]` | JSON list of days before the start |
| `PATHCREATORS_INTAKE_REMINDER_CHECK_SECONDS` | 3600 | how often the job looks (divides an hour or a day) |
