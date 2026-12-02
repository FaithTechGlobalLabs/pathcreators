# Home dashboard (X-10)

`GET /api/me/home` (`pathcreators/api/me.py`): one read for the signed-in home page, role-aware.

| Field | What |
| --- | --- |
| `role` | `admin`, `manager` (manages any event), `leader`, `builder`, `participant` (from the current team), `newcomer` (no team, nothing to manage) |
| `team` | The current team: on a live event first, else the next upcoming, else the latest past. With `my_intake` ("step N of M"), `next_action` (`{kind, label, href}`, the same rules as `GET /api/teams/mine`, `domain/teams/mine.py`) and `status_strip` |
| `team.status_strip` | `deploy` (state, app URL), `environment` (the team page checklist's state, `ready`), `ai` (percent of the binding limit, `limiting` + `limiting_label`: budget, spend cap, tokens or requests), `window` (`state`, `opens_at`, `closes_at`: the countdown's end) |
| `other_teams` | Teams besides the current one |
| `managed_events` | Managers and admins: events they manage (live, upcoming, latest past; at most 20) with `counts` (teams per status, people, `attention`) and an `href`; null for everyone else |

**Cost.** `my_teams` is one statement; the status strip one more (quota, environment and the
latest deploy as scalar subqueries) plus the spend-cap maths once the team has a quota; the
events section is `list_events` plus `domain/events/counts.py` (two statements). Nothing is
written.

**Caching.** Times are absolute, so the body only changes when something real does. The answer
carries an `ETag` and `Cache-Control: private, max-age=15` (`Vary: Cookie`); a matching
`If-None-Match` gets `304` with no body.
