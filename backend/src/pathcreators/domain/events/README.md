# Events (EVT-01, EVT-02, EVT-03)

An event has a name, an IANA time zone (times are stored in UTC and entered and shown in it),
its start and end, when building starts, when AI access opens and closes (the "window",
GW-02/GW-07, at least an hour), how many teams and how big, each team's default quotas (AI
tokens, AI requests, design searches) and a per-team spend cap in whole US dollars.

## API (`pathcreators/api/events/`)

| Endpoint | Who |
| --- | --- |
| `GET /api/events` | anyone signed in; lists only the events you manage (each with `counts`, below) |
| `GET /api/events/defaults` | anyone signed in; the default time zone for a new event |
| `POST /api/events` | admins and platform-wide event managers |
| `GET /api/events/{id}` | admins and managers of that event (or of every event) |
| `PATCH /api/events/{id}` | the same; once AI access opens only name, team limits, spend cap and auto-approve (else 409 `event_locked` with `fields`) |
| `GET /api/events/{id}/audit` | the same; the event's audit log |
| `POST /api/events/{id}/window/close` | the same; AI access ends now (EVT-03). 409 `window_not_open` / `window_already_closed` |
| `POST /api/events/{id}/window/extend` | the same; `{"closes_at"}` later than now and the current close, up to `window_latest_close` (also reopens after an early close). 422 `invalid_window` with `fields.closes_at` |
| `GET /api/events/{id}/access` | the same; teams, members and who is suspended (GW-08) |
| `POST /api/events/{id}/teams/{team}/suspend`, `/restore` | the same; a whole team (GW-08), optional `reason` |
| `POST /api/events/{id}/teams/{team}/members/{user}/suspend`, `/restore` | the same; one person on that team |

**Counts (X-10).** Every `EventOut` (list, one event, and the answers of every change) carries
`counts`: `teams` per status (`pending`, `approved`, `rejected`, `withdrawn`), `members` and
`builders` on pending or approved teams, and `attention`: `pending_approvals`,
`open_help_requests` (open + in progress), `unassigned_help_requests` and their `total`, the
"Needs you" chips the events list, event page and console share. `counts.py` reads them for any
number of events in two statements. Only managers ever get an `EventOut`; participants see the
`EventBriefOut` on their teams, with no counts.

Every create and change is written to the audit log in the same transaction. An edit locks
the event's row (`SELECT ... FOR UPDATE`) and is checked against it, and check constraints
repeat the ordering rules in Postgres. "Opens in the future" is checked only when the opening
time changes, so E06.S4's window extend/close path can reuse `validation.validate`. A rule break
answers 422 with `{"code": "invalid_event", "message": "2 fields need attention.", "fields":
{"window_closes_at": "AI access has to close after it opens.", ...}}`. The rules are in
`validation.py`.

## Close early, extend, suspend (E06.S4)

Close early and extend (`window.py`) move `window_closes_at` itself; `window_closed_early_at`
records an early close (while set, the window may be under an hour or end before building
starts; the check constraints allow exactly that). Builder tokens expire from the current close
plus grace, so they follow with no new sign-in. **`ends_at` never moves**: an extension may run
past it up to `ends_at` + `builder_token_hard_cap_seconds` (24 h by default; no token works
later than that), which `EventOut.window_latest_close` reports. Ordinary edits (`PATCH`) still
can't close after the end (`validate(latest_close=None)`), and a saved close is not re-checked
by edits that don't touch the times it is measured against.

Suspensions (`gateway/access/suspensions.py`, table `access_suspensions`): a builder's is per
person per event (`(event_id, user_id)`), so leaving and rejoining, or moving to another team of
the event, doesn't escape it; a team's stays with that team (a leader who withdraws and
registers a new team, approved at once with `auto_approve_teams`, starts unsuspended: suspend
the new team too). Restoring deletes the row. The optional reason lives only on the row
(visible to managers; the audit log records only that a reason was given) and is deleted on
restore, on account deletion and 30 days after the event (`gateway/access/personal_data.py`).

Once the window plus the 1-hour grace has passed, a builder token is "expired", not invalid:
the gateway still answers "event closed" (429, no retry). Revoked or unknown tokens are 401. Every change here is
audited (`event.window_closed_early`, `event.window_extended`, `team.ai_suspended`,
`team.ai_restored`, `builder.ai_suspended`, `builder.ai_restored`) and emits `event.updated` or
`access.suspended` / `access.restored`. The gateways drop their cached answers on every replica
through Redis pub/sub as soon as the outbox dispatches (`gateway/access/invalidation.py`); the
cache lifetime (`builder_token_cache_seconds`, 10 s) is the fallback.

`auto_approve_teams` (D-11, E05.S4) approves teams as they register, up to `max_teams`;
off (the default), an event manager approves each one. Approval itself lives in the teams
feature (`domain/teams/approval.py`).

`miro_mode` (E08.S1, ADR-007) is `board_per_team` (the default: each approved team gets its own
Miro board from the template) or `frame_per_team` (one shared board, a frame per team, where
**every team can see and edit every other team's frame**). `frame_per_team` is a fallback:
only when the server allows it (`PATHCREATORS_MIRO_MODE_ALLOWED=board_or_frame`), only admins
may choose it (403 `admins_only`, 409 `frame_mode_off`), and like the times it is locked once AI
access opens. It applies to boards made after the change. Boards live in `domain/boards/`.

## Spend cap (COST-01, E13.S3)

A team's **fixed costs** follow from what PathCreators provisions for it, not from what it uses,
over its real lifetime: hosting (its share of a node, from the namespace ResourceQuota) from
set-up (`spend_provisioning_lead_hours`, 72 h, before AI access opens, or the team's approval if
earlier) until its app is removed 14 days after the close; its database (the size limit up to the
120 % hard stop) until it is deleted 30 days after (D-10); builds for each day of AI access plus a
set-up allowance; and design searches (0 until E10 prices them). The model and its prices live in
`pathcreators/spend`; prices are data (`spend_prices`, `PUT /api/spend/prices/{key}`, admins),
each an estimate from ADR-005 / ADR-004 until confirmed.

* Saving an event (create, or a change to the cap, the window or the design quota) answers 422
  `invalid_event` with `fields.spend_cap_usd` when the cap doesn't cover the fixed costs plus
  `spend_min_ai_budget_usd` ($1), naming each cost and the lowest cap that works. Extending AI
  access is checked the same way (422 `invalid_window`, `fields.closes_at`). A change that doesn't
  make an over-cap event worse is allowed, and other edits are never blocked by a price rise.
* A team's AI budget is the cap minus *its* fixed costs (`spend.costs.max_ai_budget_micros`:
  its own database limit and approval time), never lowered below what it used. Quota
  provisioning starts from it, the quota CLI refuses more, and the gateway clamps to it.
* A price change re-derives the budgets of events whose AI access hasn't opened; events already
  open keep the prices they opened with (`spend_event_prices`).
* Every event answer carries `spend`: the fixed costs per team and their hours, the AI budget,
  the minimum cap, `within_cap`, `prices_frozen` and `estimate`. The console's breakdown is
  `GET /api/spend/events/{id}`.

## Capacity estimate (EVT-02)

Every event answer carries `capacity`: the expected load if every team is full and uses its
quota, against upstream capacity. Volume is per hour (quota over the window, times a peak
factor); concurrency is teams x builders; events whose AI access overlaps are summed (D-04).
`status` is `ok`, `warning` (some load is over capacity, or capacity is 0) or `unknown` (some
capacity isn't set). It never blocks a save. The maths is in `capacity.py`.

Capacity comes from a `CapacityProvider`. Until the upstream pool lands (E06.S2) it is
configuration, read by `SettingsCapacityProvider`:

| Environment variable | Meaning |
| --- | --- |
| `PATHCREATORS_CAPACITY_AI_TOKENS_PER_HOUR` | Claude tokens per hour across every upstream key |
| `PATHCREATORS_CAPACITY_AI_REQUESTS_PER_HOUR` | Claude requests per hour across every key |
| `PATHCREATORS_CAPACITY_AI_CONCURRENT_BUILDERS` | builders who can use Claude at the same time |
| `PATHCREATORS_CAPACITY_DESIGN_REQUESTS_PER_HOUR` | Mobbin calls per hour the licence allows (A-3) |
| `PATHCREATORS_CAPACITY_PEAK_FACTOR` | busiest hour vs the average (default 2.0) |
| `PATHCREATORS_EVENTS_DEFAULT_TIMEZONE` | IANA zone new events start with (default `UTC`) |

Unset means unknown, never "plenty"; 0 means no capacity. E06.S2 or E12.S4 replace the source with
`set_capacity_provider(...)` from their own module; nothing here needs editing.
