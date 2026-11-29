# Events (EVT-01, EVT-02)

An event has a name, an IANA time zone (times are stored in UTC and entered and shown in it),
its start and end, when building starts, when AI access opens and closes (the "window",
GW-02/GW-07, at least an hour), how many teams and how big, each team's default quotas (AI
tokens, AI requests, design searches) and a per-team spend cap in whole US dollars.

## API (`pathcreators/api/events/`)

| Endpoint | Who |
| --- | --- |
| `GET /api/events` | anyone signed in; lists only the events you manage |
| `GET /api/events/defaults` | anyone signed in; the default time zone for a new event |
| `POST /api/events` | admins and platform-wide event managers |
| `GET /api/events/{id}` | admins and managers of that event (or of every event) |
| `PATCH /api/events/{id}` | the same; once AI access opens only name, team limits, spend cap and auto-approve (else 409 `event_locked` with `fields`) |
| `GET /api/events/{id}/audit` | the same; the event's audit log |

Every create and change is written to the audit log in the same transaction. An edit locks
the event's row (`SELECT ... FOR UPDATE`) and is checked against it, and check constraints
repeat the ordering rules in Postgres. "Opens in the future" is checked only when the opening
time changes, so E06.S4's window extend/close path can reuse `validation.validate`. A rule break
answers 422 with `{"code": "invalid_event", "message": "2 fields need attention.", "fields":
{"window_closes_at": "AI access has to close after it opens.", ...}}`. The rules are in
`validation.py`.

`auto_approve_teams` (D-11, E05.S4) approves teams as they register, up to `max_teams`;
off (the default), an event manager approves each one. Approval itself lives in the teams
feature (`domain/teams/approval.py`).

`miro_mode` (E08.S1, ADR-007) is `board_per_team` (the default: each approved team gets its own
Miro board from the template) or `frame_per_team` (one shared board, a frame per team, where
**every team can see and edit every other team's frame**). `frame_per_team` is a fallback:
only when the server allows it (`PATHCREATORS_MIRO_MODE_ALLOWED=board_or_frame`), only admins
may choose it (403 `admins_only`, 409 `frame_mode_off`), and like the times it is locked once AI
access opens. It applies to boards made after the change. Boards live in `domain/boards/`.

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
