# Pilot plan: one team through the full journey (E15.S2)

**Story:** E15.S2, "A real team completes the full journey" (W10, metrics M-1 … M-9 in
[requirements-v2 §2.3](../requirements-v2.md)). **Task:** E15.S2.T1, the plan and the harness.
**Status:** plan written; harness built and smoke-tested (T1). The full run (T2) ran on
2026-11-30 on this Mac and, for the URL-pointable phases, on DigitalOcean staging
([harness.md §5.1](harness.md#51-how-t2-was-run-2026-11-30-this-mac), [results/](results/)). The
retro and fix list (T3) are in [retro.md](retro.md).

## 1. What this pilot is

Under [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md) nobody can be recruited
while PathCreators is being built. So the "real team" is a **simulated pilot**: four synthetic
personas with different skills who drive the real product end to end. Nothing in the product
is mocked. Only things outside it are replaced by local stand-ins: the cluster, email, GitHub,
Mobbin, Miro, the model, and the people.

The simulated pilot has to show three things:

1. The whole journey works in order for a mixed team: registration, intake, approval,
   environments, Creator install, build night with the AI and design gateways, deploy, close,
   and the close-policy timers.
2. Every success metric M-1 … M-9 can be measured from the product's own records, and meets
   its target.
3. When things go wrong (an upstream outage, an exhausted quota, a broken build, a shared
   token, a call for help), the right person sees it and can act.

The pilot with real people is a go-live item. Its plan is in §10.

## 2. The team and the observers

### 2.1 The team: Lamplight, at "Pilot Build Night"

Maya and Daniel are the personas from the FaithTech skill dry runs
([01](../../skill/faithtech/dry-runs/01-new-builder-maya.md),
[02](../../skill/faithtech/dry-runs/02-experienced-builder-daniel.md)). Lena is the leader the
backend's end-to-end tests already use. Grace is new: the team needs one person who never
touches Claude Code. The definitions are in `backend/tests/pilot/personas.py`.

| Persona | Role | Skill (intake) | Device | GitHub | What the persona tests |
| --- | --- | --- | --- | --- | --- |
| **Lena Leader**, youth pastor | Leader, not a builder | some experience | Ubuntu, Firefox | `lena-leads` | Registration and invites, project summary, creating the repository, the close (moving the repository to her account, downloading the database copy) |
| **Maya Haddad**, nurse | Builder (new) | never built | Windows 11, PowerShell 5.1, no Docker | `maya-makes` | M-2 on Windows, guidance for a new builder, the quota-exhausted message, `/help-me` and **Get help** |
| **Daniel Mansour**, backend developer | Builder (experienced) | experienced | macOS 15, Docker, `gh` | `daniel-pcdemo-x9` | M-2 on macOS, the first deploy and a broken build, the token-sharing alert and sign-out |
| **Grace Nasser**, designer and storyteller | Participant | never built | iPad and a shared laptop; web only | none | M-3 (signs up for nothing), the participant journey without a laptop, and the M-8 edge case (a member with no GitHub account) |

### 2.2 Observers and roles

In the simulation, each observer is a scripted actor with its own signed-in session. With real
people, each one is a person (§10.4).

| Observer | Simulated by | Watches and does |
| --- | --- | --- |
| **Sam**, event manager | Persona with the `event-manager` role | Creates the event, reviews the intake summary, approves the team, watches the console (readiness, alerts, spend, help inbox), answers the help request, signs out the shared token, raises the quota, closes AI access, reads the close report |
| **Amal**, FaithTech admin | Persona with the `admin` role | Registers the upstream pool (two keys, two tiers, declared limits), reads capacity (M-6), injects the upstream outage, owns the stand-ins |
| **Timekeeper** | The harness (`timeline.py`) | Records the schedule milestones, each builder's install timing (M-2), every probe and incident with its injected, detected and resolved times |
| **Note-taker** | The harness's `observe()` and step log | One line per notable thing each persona saw (checklist state, messages), plus every failed step with the error |
| **Metrics owner** | `python -m tests.pilot.collect` | Runs the collectors after the run (and again at +24 h, +14 d and +30 d for M-9 on a real event), and publishes the results |

## 3. Stand-ins

| Real thing | Smoke run (T1, in process) | Full run (T2) |
| --- | --- | --- |
| DigitalOcean cluster | In-memory Kubernetes API with the real namespace reconciler | Shared k3d `pc-e01s2`, namespaces `pc-e15s2-*` only |
| Teams database server | The test Postgres with a non-superuser admin (like `doadmin`), the real database part | Terraform `local-data` stand-in on `pc-e01s2` |
| Email provider | In-memory mailbox | Mailpit (compose stack or in-cluster) |
| GitHub org and App | Fake GitHub over HTTP with real git repositories | Same fake GitHub; deploy workflow run by `tests/fakes/actions` |
| Anthropic API | Fake Anthropic API behind `https://api.anthropic.com`, in-memory router, egress trap | Scripted fake Anthropic upstream as a process; the **real Claude Code CLI** through `creator` |
| Mobbin | (not in the smoke run) | Fake Mobbin behind the real design gateway |
| Miro | (not configured: logged and skipped) | Fake Miro API (`backend/tests/fakes/miro`) |
| Installer and devices | Device flow plus first gateway reply | Real `install.sh` in an Ubuntu container (Daniel's stand-in), `install.ps1` under PowerShell 7 (Maya's stand-in); real Windows 5.1 and macOS are go-live |
| People | Scripted personas | Scripted personas; Playwright for the browser steps (`frontend/e2e/readiness-demo.spec.ts` pattern) |

## 4. Schedule

### 4.1 The journey, real schedule vs. compressed time

The **real** column is the schedule for a real event (and for §10). The **compressed**
column is what the harness does. The smoke run covers registration to the 30-day close in
about ten seconds.

| # | Phase | Real schedule | Compressed (harness) | Who |
| --- | --- | --- | --- | --- |
| 0 | Platform set-up: upstreams, keys, event | T−4 weeks | Seconds 0–1: admin API, `POST /api/events` 2 days ahead | Amal, Sam |
| 1 | **Registration**: register, invite three, accept, mark builders | T−3 weeks | Email invites from the in-memory mailbox / Mailpit | Lena, all |
| 2 | **Intake**: skill, roles, device, GitHub username (checked on the fake GitHub); project summary | By T−7 days | All four, through the intake API (T2: the wizard in the browser) | All |
| 3 | **Approval**: intake summary reviewed, team approved; AI quota and environment row created | T−5 days | Event still 2 days ahead, inside the 72 h provisioning lead | Sam |
| 4 | **Environments**: hosting space, database, web address; Lena creates the repository; invitations accepted | T−5 to T−2 days | The orchestrator's job runs straight away; invitations accepted on the fake GitHub, webhooks replayed | Orchestrator, Lena, builders |
| 5 | **Event start**: AI window opens | T 18:00 | Event times moved to *now*; build start set 10 min ahead | Harness |
| 6 | **Creator install** and first session (M-1, M-2) | T 18:00–18:30 (or an install evening at T−2 days) | Device flow and first gateway reply (T2: real installer, `creator setup`, real Claude Code) | Maya, Daniel |
| 7 | **Build night**: AI gateway (and the design gateway in T2), commits, deploy; the incidents (§6) | T 18:30–23:30 | Build start moved to *now*; turns, incidents in order | Builders, Sam, Amal |
| 8 | **Deploy**: push to live, then a broken build | During build night | T2 only: the template's workflow on `pc-e01s2` | Daniel |
| 9 | **Close**: AI access closed; close job; environments closed | T 23:30 | Sam closes early through the API; `close_due_events` with no grace | Sam, worker |
| 10 | **Close policy timers**: archive and copy at the end, transfer after 24 h notice, app removed at day 14, database dropped at day 30 | T+0 to T+30 days | Orchestrator clock moved to end+5 min, +24 h, +14 d, +30 d | Worker, Lena |
| 11 | **Metrics and retro** | T+1 day (M-9 again at T+14 and T+31) | Collectors run, results written | Metrics owner, everyone |

### 4.2 How time is compressed

There is **no global controllable clock** in the product. The test suite combines four
techniques, and the harness uses them the same way:

1. **Event times relative to now.** Events are created a set time ahead
   (`tests/db/_events_support.py::event_times`; 2 days puts approval inside the 72 h
   provisioning lead).
2. **Moving the event's times in the database** to jump to a milestone
   (`tests/db/test_teams_api.py::start_event_now`, the E13 close demos). The harness only ever
   moves a time **to now, never into the past**. That keeps every recorded timestamp (intake
   saved, invitation sent, first request) in the right order relative to the milestone.
   `timeline.milestones` records the real moment of each jump, and the collectors use it in
   place of the event row.
3. **Injectable clocks**:
   - the orchestrator's `clock` (`tests/db/_orchestrator_support.Clock`) for the close policy's
     24 h, 14-day and 30-day steps;
   - `close_due_events(now=…, grace=…)` for the cut-off;
   - the device router's `utcnow` (the harness does not move it, because token timestamps feed
     M-1 and M-2; it shortens the poll interval with `PATHCREATORS_DEVICE_POLL_INTERVAL_SECONDS=1`).
4. **Short settings on a running stack** (T2, where clocks can't be injected):
   - `PATHCREATORS_CLOSE_POLICY_APP_KEEP_DAYS=0` and `_DATABASE_KEEP_DAYS=0` (both allowed
     to be 0), and `_REPO_TRANSFER_DAYS=1` (its minimum);
   - `PATHCREATORS_BUILDER_TOKEN_GRACE_SECONDS=0`;
   - `PATHCREATORS_QUOTA_CACHE_SECONDS=0` and `PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS=0`;
   - `PATHCREATORS_EVENT_CLOSE_CHECK_SECONDS=10`;
   - for the 24 h transfer notice, `team_closes.transfer_notice_until` moved to now. This is
     the only database edit to close-policy state, and it is recorded in the timeline.

## 5. The metrics: how each is measured

The collectors are in `backend/tests/pilot/metrics.py`. Each one reads the platform database
as its owner or a read-only role, plus the run's timeline. It returns the value, the target,
pass / fail / tracked, the method in words and the evidence rows. Where the product already
has a rule, the collector calls the product's own code instead of restating it. Results go to
`docs/pilot/results/<run>.json` (everything) and `<run>.md` (the summary for the review).

| Metric | Target | How it is measured | Source | Recorded as |
| --- | --- | --- | --- | --- |
| **M-1** Builders who can use Claude before build time | 100% of builders who ran the installer | Builders of approved teams with a builder token issued before build start (denominator: they ran the installer and `creator login`). Of those, the ones whose first `outcome = 'ok'` request is before build start (numerator). | `memberships`, `builder_tokens.created_at`, `ai_usage_records` (`builder_id`, `occurred_at`, `outcome`) | `n/m (%)`, each builder's first token and first ok request |
| **M-2** Installer start to a working Claude Code session | ≤ 10 min on a supported device | **Client side:** the timeline's `installs`, from installer start to the first successful Claude Code reply (T2: `install.sh` / `install.ps1` → `creator login` → `creator setup --yes` → `claude -p` returns). **Server-side cross-check:** first device code to first ok gateway request. | Timeline; `device_authorizations.created_at`, `ai_usage_records` | Slowest install in seconds, each install with its checkpoints |
| **M-3** Participants who had to sign up or pay for another tool | 0 | Each persona's journey lists every account it needs (`external_accounts`). Only PathCreators, Pathfinder and a free GitHub account are allowed. Backed by the **egress trap**: any request a stand-in sees for a host that isn't ours is recorded. With real people: survey question 3 (§10.6). | Timeline (`external_accounts`, `accounts_checked`, `egress`) | Count, of the participants checked |
| **M-4** Teams with a completed intake (GitHub usernames for builders) before the event | 100% | The product's completeness rule (`missing_answers`, through the intake summary's `members_of`): skill level and a role for everyone, device and GitHub username for builders. Every member of every approved team must be complete, with no intake saved after the event started. | `intakes`, `memberships`, `teams`; same numbers as `GET /api/intake-summary/events/{id}` | `n/m teams`, each member's status and what is missing |
| **M-5** Requests accepted outside the window or above quota | 0 | **Window:** every accepted request (not `denied:*`, `refused:*` or `capacity_busy`) must fall inside the open window, rebuilt from the event plus the audit log's `event.window_closed_early` / `event.window_extended`. **Quota:** none accepted once the team had used up a limit in force at that moment. This uses running totals with the product's `counts_as_request` and `quota_tokens`, and limits rebuilt from `quota.changed` audit entries. **Design:** `design_usage.requests` ≤ the design quota. **Probes:** every deliberate probe (over quota, after close) must be refused. Denials happen before a request is tied to a team, so they are not usage records. On a stack, `pathcreators_gateway_requests_total{status_class="denied"}` counts them. | `ai_usage_records`, `audit_events`, `team_quotas`, `design_usage`, timeline `probes`, gateway `/metrics` | Count of accepted violations, the rebuilt window, probes and their answers |
| **M-6** Upstream capacity used vs. available | Tracked; target set after the pilot | Per upstream: requests and tokens served, the busiest minute, and the declared limits (`upstreams.limits`, the same figures as `GET /api/admin/ai-gateway/capacity`). Utilisation = busiest minute ÷ requests-per-minute limit, and tokens over the window ÷ (tokens-per-minute × window minutes). Requests that failed over are counted on the upstream that served them. | `ai_usage_records.upstream`, `.attempts`; `upstreams.limits` | Peak utilisation %, a per-upstream table |
| **M-7** Teams over their spend cap | 0 | The console's spend breakdown (`event_spend`): actual AI spend plus the hosting, database and CI estimates, per approved team, against the cap. AI spend is cross-checked against the sum of `ai_usage_records.cost_micros`. | `team_quotas`, `events.spend_cap_usd`, `ai_usage_records`; `GET /api/spend/events/{id}` | Count over the cap, each team's spend and ceiling |
| **M-8** Teams with a repository and all members invited before build time | 100% | `team_repositories.created_on_github_at` before build start, and for every member who gave a GitHub username, `team_repo_collaborators.invited_at` before build start. A builder without a username fails the team. A participant without one is listed (see §11, finding 1). | `team_repositories`, `team_repo_collaborators`, `intakes` | `n/m teams`, each member's invite and acceptance |
| **M-9** Hosting resources handled per the close policy | 100%, within 24 h | Every approved team has a `team_closes` row once the event closed. Each step that is due by the time of measuring (archive, transfer offer, database copy, app removal, database drop) has finished (`succeeded` or `skipped`) within 24 h of its `due_at`. A step that ran again, like the second copy after the app is removed, is judged on its first completion, taken from the audit log. | `access_closures`, `team_closes`, `team_close_steps`, `audit_events` (`team_close.step_done`); same rows as `GET /api/team-close/events/{id}/report` | `n/m teams`, each step with hours after due |

When to measure, on a real event: M-1, M-2, M-4 and M-8 right after build start (the
collectors' "before" rules make a later run give the same answer). M-3, M-5, M-6 and M-7 after
the close. M-9 at close + 25 h, close + 15 days and close + 31 days, with `--as-of`.

## 6. Incidents to inject

Each incident is injected on purpose during build night and recorded in the timeline with
when it was injected, when and by whom it was detected, and how and when it was resolved.

| Incident | How it is injected | What should happen | Detected by | Pass when |
| --- | --- | --- | --- | --- |
| **Upstream outage** | The primary upstream answers 503 (smoke: the in-memory router marks it down; T2: stop the fake upstream process) | The gateway fails over to the tier-2 upstream; builders see no error; T2: `upstream_unhealthy` alert to on-call, not to managers | Usage records list the failed attempt (`attempts`); M-6 counts failed-over requests; T2: alert in Alertmanager stand-in | Every turn during the outage answered; no event-manager email |
| **Quota exhaustion** | The operator command cuts the team's request limit (`python -m pathcreators.gateway.quota set <team> --requests N`, go-live G-27) | Maya's next turn is refused with the plain "team quota reached" message (429); a probe after that is also refused; `quota_100` alert to Sam; Sam raises the limit and Maya continues | Maya's Claude Code message; console alert; T2: Mailpit | Refused at the limit, never accepted above it (M-5), and working again after the raise |
| **Broken build** | Daniel pushes a commit with a fake secret (`sk_test_` plus random characters), then one that fails to start (T2, the E07 deploy workflow on `pc-e01s2`) | The secret scan stops the first one before the build; the team page shows the failure and the previous version stays live; the second one fails its rollout and the old pods keep serving | Team page deployment status (`GET /api/deployments/teams/{id}`), the workflow log | Previous version still serving; failure visible to the team; Claude's advice matches the skill (F14–F16) |
| **Token-sharing sighting** | Daniel's builder token is used from 4 other networks through a second gateway replica | `token_many_networks` alert; the console flags the sign-in; Sam signs that computer out; Daniel runs `creator login` again | `alerts.evaluate`, `GET /api/alerts/events/{id}` `token_flags` | Flag raised, token revoked, Daniel back in with a new token |
| **Help request** | Maya clicks **Get help** ("My live page says 'The database is unavailable right now.'"); T2 also `creator doctor --send` | The request reaches Sam's inbox with the team context; Sam resolves it | `GET /api/help/events/{id}` | In the inbox, resolved, Maya sees it resolved |

The smoke run injects four of the five. The broken build needs the deploy workflow and the
local registry on `pc-e01s2`, so it is T2 (the smoke results show it as "not injected").

## 7. Exit criteria

The simulated pilot (T2) is done when all of these hold:

1. Every phase in §4.1 completed for every persona, with no failed step left unexplained in
   the results' "Steps that failed" section.
2. M-1, M-3, M-4, M-5, M-7, M-8 and M-9 meet their targets, and M-2 meets ≤ 10 min for both
   builders on the stand-in devices. M-6 is recorded with per-upstream numbers.
3. All five incidents were injected, detected by the expected observer, and resolved, with
   times in the results.
4. The accessibility audit (E11.S3) and adversarial review (E14.S6) findings that affect the
   journey are fixed or explicitly deferred, and the runbook (E15.S1) was followed for each
   incident, with gaps noted.
5. Every `pc-e15s2-*` namespace, container and process the run started is gone.
6. The retro (§8) is held and its fix list is agreed, as E15.S2.T3 requires.

## 8. Retro format

Held within a day of the run (with real people: within a week). 60 minutes. The input is the
results Markdown and JSON, the timeline, and the runbook as it was used.

1. **Metrics review (15 min):** each metric, its value against the target, and the evidence.
   Any metric that passed only on a technicality gets a line.
2. **Journey walk (20 min):** phase by phase, per persona: where they waited, where they were
   confused, what Claude said that was wrong for them (from the observations and failed steps).
3. **Incidents (15 min):** for each one, time to detect and time to resolve, who noticed
   first, and whether the runbook step was right.
4. **Fix list (10 min):** each finding becomes one row with an ID, a severity
   (blocker / before launch / later), an owner, and **ship now** or **defer by agreement**.
   That table goes into `docs/pilot/retro-<run>.md` and is E15.S2.T3's input.

## 9. Running it

- **Smoke run (now):** `cd backend && uv run pytest tests/pilot/test_pilot_smoke.py -v -s`.
  Add `PC_PILOT_RESULTS_DIR=../docs/pilot/results` to keep the files as a recorded run. It is
  part of `just test`.
- **Full run (T2):** see [harness.md §5](harness.md#5-what-t2-adds).
- **Collect against any stack:** `uv run python -m tests.pilot.collect --event <id> --run <name>
  --database-url-file <file> [--timeline <file>] [--as-of <time>]`.

## 10. Pilot with real people (go-live)

This replaces the simulation once a FaithTech programme lead can recruit, and before the first
real event (E15.S3). It reuses the same collectors: the observers fill the timeline instead of
the harness.

### 10.1 Prerequisites (go-live items)

From [go-live.md](../ops/go-live.md):

| Need | Go-live item |
| --- | --- |
| A staging environment on real infrastructure with a real domain | G-2, G-3, G-4 |
| Real email for sign-in and alerts | G-5, G-30 |
| The GitHub org, App and template repository | G-8, G-8b, G-8c |
| A real AI budget: an Anthropic workspace with a spend limit, keys registered as upstreams | G-23, G-25, G-27 |
| Signed Creator releases, run once on real Windows (PowerShell 5.1 and 7) and macOS | G-26, G-29, G-31 |
| Mobbin plan and key, Miro app and template board | G-20, G-21 |
| Close-policy storage and the privacy notice's keep periods | G-32 |
| Observability receivers | G-10 |
| The skill dry runs with real builders (can share sessions with this pilot) | G-41 |

### 10.2 Recruiting

- **One team of 3 to 5 people**, recruited through a FaithTech programme lead from a church
  or ministry with a real need: one leader, one new builder, one experienced builder, and at
  least one non-builder (designer, storyteller or domain expert). It should be the same mix
  as the personas.
- At least one builder on **Windows** and one on **macOS**, on their own laptops, set up only
  as the event's instructions say.
- Nobody from the PathCreators team, and nobody who has watched it being built.
- Adults only (18+).
- People who can come to a real build night and be reached for a 30-minute retro call within
  a week.

### 10.3 Consent

Before anything is recorded, read the consent text and get a written yes (an email or a
signed sheet). Base it on the dry-run protocol's text
([PROTOCOL.md, "Consent and recording"](../../skill/faithtech/dry-runs/PROTOCOL.md)), adding:

- that the team's usage (requests, tokens, costs, timings) is recorded per person to measure
  the pilot, with no prompt or response content (the gateway never stores it);
- that an observer will time their install and note where they get stuck;
- that the close policy applies to their work: the repository is archived, and they can move
  it to their own account for 30 days; the app is removed after 14 days; the database is
  deleted after 30 days, with a download offered before that (D-10);
- that they can withdraw at any time, and their data is then deleted
  (`/api/privacy/me/deletion`).

### 10.4 People on our side

- **Event manager:** runs the console.
- **Admin on call:** for upstream and infrastructure.
- **Facilitator:** the only one who speaks to the team, and only when someone has been stuck
  for 5 minutes or asks.
- **Two note-takers:** one for the builders, one for the participants.
- **Timekeeper:** fills the timeline: install start and first reply per builder, incidents.

### 10.5 Schedule

| When | What |
| --- | --- |
| T−6 weeks | Recruit; send the consent text and the privacy notice |
| T−3 weeks | Event created; registration link to the leader |
| T−7 days | Intake deadline (intake reminders go out automatically) |
| T−5 days | Approval; environments come up |
| T−2 days | Optional install evening: observers time each install (M-2) |
| T | Build night (6 h): window opens 18:00, build 18:30, close 23:30. Inject only the help request and, with the admin's agreement, a quota cut-off. Never a token-sharing test on real people's tokens without telling them. |
| T+1 day | Collect M-1 … M-8 and the first M-9; survey sent |
| T+2 to T+7 days | Retro call with the team; internal retro (§8) |
| T+15 and T+31 days | M-9 again (app removal, database drop) |

### 10.6 Exit survey (feeds M-3 and the retro)

1. Did you get in and start building the way you expected? (1–5)
2. How long did the install take, roughly? Where did you wait?
3. Did you have to create an account or pay for anything other than PathCreators and GitHub?
   Which one? (**M-3**)
4. What confused you most?
5. Would you come to the next one, and would you bring someone?

### 10.7 Retention

- The pilot's timeline and results keep **no names**, only persona-style labels, before they
  are committed.
- Recordings and notes are kept in FaithTech's private storage, never in a repository, and
  deleted **90 days** after the session (as in PROTOCOL.md). The deletion date goes on each
  file.
- Product data follows the product's own retention:
  - usage records lose builder and token ids 30 days after the event;
  - help requests and token sightings follow their policies (`pathcreators.privacy`);
  - team resources follow the close policy.

## 11. Findings so far (from building the harness and the smoke run)

These need a decision or a fix. They go to E15.S2.T3's fix list unless the plan owner decides
otherwise.

1. **M-8 wording.** "All members invited" can't hold for a participant without a GitHub
   account (Grace). Requirements §3 says participants need none. The collector reads it as
   "every member who gave a GitHub username". **Requirement change recommended:** say that in
   M-8.
2. **Denials are not usage records.** Access denials (quota, window, revoked token) happen
   before a request is tied to a team, so `ai_usage_records` can't show M-5's refusals. On a
   stack they are only in the gateway's `pathcreators_gateway_requests_total{status_class=
   "denied"}`, with no per-team label. If organisers need per-team refusal counts, that's a
   product change (a team label, or a denial counter per team).
3. **A requeued close step keeps its first `due_at`.** The database copy is taken again once
   the app is removed, so its row's `finished_at` is the second run against the first due
   time. M-9 works around this with the audit log. Worth a line in the close report, or a
   `last_due_at` column.
4. **M-2 can't be measured on real Windows 5.1 or macOS here.** The T2 numbers come from
   container stand-ins. Real devices are go-live (G-26, G-31), and the real pilot's install
   evening (§10.5) is where M-2 is really measured.
5. **Miro isn't configured in the smoke run.** Approval logs `boards.not_configured` and
   carries on, which is the designed behaviour. T2 must run with the fake Miro so Grace's
   journey includes the board.
