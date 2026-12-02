# Help requests (E11.S2, TBX-04, INS-10)

A member asks the event's managers for help, from the team page (**Get help**) or from the
terminal (`creator doctor --send`). The managers work through the requests in the console's
help inbox. Feature folder, no shared zone; API in `pathcreators/api/help.py`.

| Who | How | Endpoint |
| --- | --- | --- |
| Member | Get help on the team page, optional message | `POST /api/help/teams/{team_id}` |
| Member | Follow your requests on the team page | `GET /api/help/teams/{team_id}/mine` |
| Member (leader included) | The team's unresolved requests, `?include_resolved=true` for all, with counts | `GET /api/help/teams/{team_id}` |
| Member | The team's open / in progress counts, for a badge | `GET /api/help/teams/{team_id}/count` |
| Builder | `creator doctor --send [--message …]` with the builder token | `POST /api/help/creator` |
| Event managers, admins | The inbox, `?status=open\|in_progress\|resolved` | `GET /api/help/events/{event_id}` |
| Event managers, admins | One request: team context and doctor report | `GET /api/help/requests/{id}` |
| Event managers, admins | Assign, set status, short note for the member | `PATCH /api/help/requests/{id}` |

* **The team's list (X-10)** shows every member who asked, the status and who is on it, but a
  request's `message` and the organiser's `note` only to the person who asked (`mine: true`);
  for anyone else they are null, and the doctor report is never on it. Members only: anyone
  else, the event's managers included (they have the inbox), gets 404.
* **Team context** (`context.py`): a snapshot when the request is made: team status and size,
  where the event is in its AI window, the hosting space and its parts, the repository stage,
  and the app's address if it is deployed.
* **Doctor report** (`redaction.py`): the body is capped before it is read (report cap + 16 KB,
  413), then the report is capped (`PATHCREATORS_HELP_DOCTOR_REPORT_MAX_BYTES`, 64 KB, 422),
  checked against the shape `creator doctor --json` writes (unknown keys dropped, texts and
  check count capped, 422 otherwise). Then, in every text and the message: the builder token
  that sent the request (as itself, any shape), vendor token shapes (PathCreators `pcb_`,
  Anthropic and other `sk-`, Stripe, DigitalOcean, GitLab, Google, GitHub, Hugging Face, npm,
  AWS, Slack tokens and webhooks, JWTs signed or not, Bearer/Basic), PEM and PGP private key
  blocks, URL credentials (everything between `://` and the last `@`) and `key=value` where the
  key names a secret (`password`, `pass`, `pwd`, `secret`, `token`, `api_key`..., any value
  length, quoted or not) become `[removed]`. Texts are cut only after scrubbing, and cut again
  after it so `[removed]` never overflows a column. Creator applies the same rules before
  sending (`cli/cmd/doctor_scrub.go`); both pass the shared vectors in
  `cli/cmd/testdata/secret_vectors.json`. The count removed is stored and audited; what was
  removed never is. The Go test `TestHelpRequestGolden` keeps
  `cli/cmd/testdata/help_request.golden.json` in step with the CLI, and the backend demo sends it.
* **Rate limit:** `PATHCREATORS_HELP_REQUESTS_PER_WINDOW` (5) per `PATHCREATORS_HELP_RATE_WINDOW_SECONDS`
  (1 hour) per person, counted in the database under a lock on their `users` row, so every API
  replica agrees and several teams don't multiply it. Then 429 with `Retry-After`; the team page says to find an organiser.
* **Assignment** only to the event's managers (for this event or every event) and admins.
  Assigning an open request moves it to in progress.
* **Emails** (best effort, never the member's words or report): a new request goes to the
  event's own managers (or, if it has none, the managers of every event); an assignment goes to
  the manager given it (not when you take it yourself) and tells the member someone is on it;
  resolving tells the member, with the note.
* **Audit:** `help_request.created` (source, whether a message and report came, report size,
  overall result, how many secrets were removed), `.assigned` / `.unassigned`
  (`from_user_id`, `to_user_id`: person keys E14.S5 pseudonymises on deletion and masks in
  exports), `.status_changed` (`from_status`, `to_status`), `.note_updated` (length only).
* **Personal data** (`retention.py`, `personal_data.py`, E14.S5): the `help.requests` policy
  deletes requests 30 days after the event ends (`PATHCREATORS_HELP_RETENTION_DAYS`), in batches
  of 500; the member's export lists their requests with the doctor report they sent; deleting an
  account deletes its requests (`ON DELETE CASCADE`) and unassigns a deleted manager.
