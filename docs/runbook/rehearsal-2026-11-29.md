# Runbook rehearsal, 29 November 2026

**What:** one pass through the event-manager runbook against the running product. **One person
(the rehearser) played every role**: the event manager (Sam), the FaithTech admin (Alex), the
platform team, three team leaders and all their members. Under [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md) "staging" is
the local stand-in: there were no real people, and every outside service was a fake.

**Result:** the steps below were carried out and did what the runbook said, after the
corrections listed at the end. Four product gaps were found; none blocked a step.

**Rehearsed:** creating the event (spend cap refusal, capacity notice), chat alerts and the test
message, registration and team invites, the builder tick, intakes, approve and reject, the
readiness panels, a real **Setup failed** with its alert, **Retry** and the automatic retries,
repository creation, GitHub invite chasing with **Resend invite**, the intake reminder, Creator
sign-in before and after AI access opened, the help inbox (web and `creator doctor --send`),
**Suspend AI** and **Restore AI** for one builder, the upstream outage with its provider alerts
and recovery, **Keep AI access open longer**, **Close AI access now**, the cut-off, repository
archive, the database copy and its download, a repository move and its cancellation, and the
close report with its CSV.

**Not rehearsed** (the runbook steps for these come from the product's code, screens and
tests, not from this run):

- deploys (**Last deploy**, **Your app**): no fake GitHub Actions runner;
- a full database and the cleanup window (**Open cleanup window**, **Compact**, **End cleanup**);
- Miro boards and **Get a new board link**;
- the shared sign-in alert and its **Pause AI** / **Sign out this computer** buttons;
- **Reopen AI access** after the close-out had started;
- the close reminder emails (the early close came before both of them were due);
- design inspiration (`/inspire` and the team page search);
- **Retry** on a failed close step (none failed);
- app removal after 14 days and database deletion after 30 days (scheduled, not waited for).

## The stand-in

| Piece | Stand-in |
| --- | --- |
| API, web app, Postgres, Redis, email | `just up` on ports 59660–59665 (`COMPOSE_PROJECT_NAME=pc-e15s1`); email to Mailpit |
| Worker (jobs, outbox, orchestrator) | `python -m pathcreators.jobs`, orchestrator on |
| Team hosting spaces | Shared local staging cluster `pc-e01s2`, namespaces `pc-e15s1-team-*` |
| Teams database | The stack's own Postgres (owner role), standing in for the managed teams database |
| AI gateway | `pathcreators.gateway.app` on 59668 |
| AI providers | Two fake Anthropic upstreams (tier 1 and tier 2) with a failure switch |
| GitHub | The fake GitHub with the real starter template, webhooks to the API |
| Chat channel | A fake Slack-compatible webhook receiver |

Helpers (in `scripts/runbook/`): `stack.sh up|down` starts and stops all of it; `fakes.py`
runs the fakes; `rehearse.py <phase>` performs each runbook step through the same API calls the
web app and Creator make, signed in as the right person (sign-in codes read from Mailpit);
`screens.mjs` screenshots the manager's screens with Playwright to check the wording the
runbook quotes. Raw outputs went to `.run/runbook/log/` (not committed).

Cast: Sam (event manager, every event), Alex (admin). Teams: **Lamplight** (Leah leader and
builder, Maya builder, Noah participant without a laptop), **Harbor** (Hana leader, Omar
builder on a Chromebook who doesn't accept his GitHub invite, Pia builder who never starts her
intake), **Cedar** (Ben alone, to be rejected).

Times are UTC (the event was in Europe/London, which is UTC in November).

## Step by step

### 1. Weeks before: access and platform readiness

| Runbook step | What was done | Result |
| --- | --- | --- |
| Get access | Admin granted `event-manager` (every event) to Sam and `admin` to Alex with `python -m pathcreators.domain.users grant` | "Granted event-manager to sam.manager@… (every event)". Sam signed in with the 6-digit code from the email |
| Check the platform: upstreams | Alex added two keys (**Keys** → **Save key**) and two upstreams, tier 1 and 2 (**Upstream pool** → **Add upstream**) | Both listed, enabled, **No traffic yet** |
| Check the platform: capacity | Event page read after creating the event | **We couldn't check capacity for everything**: no upstream limits entered. Correct, and matches the runbook's advice ("ask an admin") |
| (rehearsal only) | The fakes were restarted once, which gave them new keys; Alex used **Rotate key** on both | 200; requests worked on the new keys at once, no restart |

### 2. Weeks before: create the event, chat alerts

| Runbook step | What was done | Result |
| --- | --- | --- |
| Create the event with a $5 cap | **Create an event**: opens in 12 min, closes in 3 h, 3 teams of 4, 2 M tokens, 2,000 requests, 200 design searches, cap $5, approve by hand | Refused: *"Each team's fixed costs come to about $8.94 … Raise the cap to at least $10, or make AI access shorter."* |
| Raise the cap | Cap $20 | **Event created.** Spend: fixed $8.94 a team (hosting $4.57, database $3.41, builds $0.96), AI budget $11.06, **Estimate** |
| Set chat alerts | **Save webhook**, then **Send a test message** | The channel got *"This is a test. Alerts for this event will appear here."* |
| Open registration | Leaders used `/teams/register/<event id>` | Three teams registered (**Waiting for approval**) |

### 3. Teams form

| Step | What was done | Result |
| --- | --- | --- |
| Leaders invite members | **Invite by email** for each member; members followed the link and pressed **Join team** | All joined |
| Builders tick builder | Members joined as **Participant**; each builder had to tick **I'll build with Claude Code** | Worked. **Runbook corrected**: tell builders to tick it (they can't sign in with Creator otherwise) |
| Intake | Everyone but Pia answered; builders gave GitHub usernames | GitHub usernames confirmed at once (**verified**). Omar chose **Chromebook**, Noah **I don't have a laptop I can bring** |

### 4. Approving teams

| Step | What was done | Result |
| --- | --- | --- |
| Approve | **Approve** Lamplight and Harbor with a note | Approved; leaders emailed *"Your team for Rehearsal build night is approved"* |
| Reject | **Reject** Cedar: "A team needs at least two people…" | Rejected; leader emailed *"… wasn't approved"* with the reason. **Approve** still offered on the event page |
| Setup starts | Watched **Team environments** | Started at once (AI access opened in under 3 days) |

### 5. T-7 readiness checks, including a failed setup

| Step | What was done | Result |
| --- | --- | --- |
| Who is coming | Read the panel | 7 people, 6 builders, 1 participant; **Intakes done** 6; **No GitHub username** 1; **Who needs a nudge**: Omar (**Laptop not supported**), Pia (intake not started, no GitHub username), Noah (**Laptop not supported**) |
| Teams at a glance | **Only teams that need attention** | Within a minute both teams showed **Setup failed** |
| Alert | Waited for the alert run | 20:29: email to Sam *"Harbor: setting up the team's tools failed"* (and Lamplight), the same in the chat channel, and in **Alerts** |
| Setup failed playbook: read **Last error** | **Team environments** → **Database** | *"The teams database CA certificate is not set up (teams_database_ca_file)…"*: a platform setting. Handed to "platform team" (the rehearser), who set it |
| **Retry** | **Retry** on both teams | Parts showed **Trying again** with a second platform error, *"refused to create the team's database (SQLSTATE 42501)"* (the worker used the app's own database role). Platform fixed it (owner role); the automatic retries then succeeded with no further button press |
| Ready | Watched **Setup** | 20:33 both **Waiting for the repository**. The alerts had shown **Cleared** since 20:30, when **Retry** restarted the setup |
| Leaders create repositories | Team page → **Repository** → **Create repository** (suggested name kept) | 20:34 both **Ready**; GitHub invitations sent to every confirmed username |

### 6. Invite chasing

| Step | What was done | Result |
| --- | --- | --- |
| Check **Invites** | Leah, Maya and Hana accepted; Omar didn't | Lamplight *2 of 2 accepted*; Harbor *2 of 3 accepted · 1 waiting* (Pia had no username) |
| Team page → **Invitations** | Opened Harbor as the manager | Hana **Joined**, Omar **Invitation sent**, Pia **No GitHub username yet** |
| Intake reminder | The event started 20 minutes later, so the 2-day reminder was already due; instead of waiting up to an hour for the worker's hourly run, the platform ran that same job once (`python -m pathcreators.jobs run intake.reminders`). It can only send reminders that are due, once per person | Pia got *"Add your GitHub username before Rehearsal build night"*. Omar got none: his intake is complete, and the reminder is about the intake, not GitHub |
| **Resend invite** (manager) | For Omar | New invitation sent |
| Pia finishes the intake | Gave a username | Invited by GitHub within seconds (**Invitation sent**), accepted |
| Builders sign in early | `creator login` (device flow) before AI access opened, then a prompt | Sign-in worked; the prompt got *"the build window for Rehearsal build night has not opened yet. It opens on Sun 29 Nov at 20:39 (Europe/London time)."* |
| AI access opens | 20:39, same prompt | Answered. **Builders signed in** counts went up |

**Runbook corrected:** the reminder doesn't chase GitHub invitations; the runbook now says
GitHub invitations are chased only with **Resend invite** and a message to the person.

### 6b. Support cases

| Step | What was done | Result |
| --- | --- | --- |
| A team asks | Hana pressed **Get help**: "Omar says he never got the GitHub invite." | Sam emailed *"A team at Rehearsal build night asked for help"*; request in **Help requests** → **Open** |
| Read the context | **Show the team context and doctor report** | Team approved, 3 builders, event open, every part succeeded, repository ready |
| Assign | **Assigned to** Sam | **In progress**; Hana emailed *"Someone is looking at your help request"* |
| Fix | Omar accepted after the resend | **Joined** |
| Resolve with a note | **Note for the member**, **Status** → **Resolved** | Hana emailed *"Your help request is resolved"* with the note; her team page shows it |
| A builder runs `creator doctor --send` | Maya sent Creator's standard report | Arrived with **Doctor: 1 failed** (AI gateway), each check readable; assigned and noted |
| Pause a builder | **Members of Harbor** → **Suspend AI** (Omar), reason "shared his sign-in" | His next prompt: *"your AI access is paused by the event team. Please talk to an organiser at the help desk."* **Restore AI**: working again within 12 s |

### 7. Gateway outage

| Step | What was done | Result |
| --- | --- | --- |
| Tier 1 fails | Fake tier-1 upstream switched to answer 500 | All 6 builder prompts answered by tier 2. **Upstream pool**: tier 1 **Failing, cooling down**, **Last error: probe: http 500** |
| Both fail | Tier 2 switched to 500 too; builders kept prompting for 3 minutes (125 prompts) | Every prompt: *"AI capacity is busy right now. Try again in 30 seconds. If this keeps happening, tell an organiser."* Console request log: **none available · capacity busy** |
| Alerts | Waited | 20:44 (about 2 min in): emails to Alex and Sam *"An AI provider connection is failing (mock-primary)"* and (mock-fallback); **Alerts** shows both **All events** · **Still happening**. No chat message, no event alert (see gap 1) |
| Recover | Both upstreams back to normal | First prompt answered within seconds; alerts **Cleared** at 20:50 |
| Give the time back | **Keep AI access open longer**: +30 min, reason "AI was down for about 10 minutes" | Closing time 23:27 → 23:57 |

**Rehearsal correction (tooling, not product):** on the first try the fake upstreams kept
answering the gateway's health probe while "failing", so the gateway kept closing its breaker
and no alert fired. The fake now fails its probe endpoint too (a real outage does); the drill
was re-run on fixed fakes (admin **Edit** → **Address** pointed both upstreams at them).

**Runbook corrected:** the outage page now warns that one-event managers don't get the
provider email, and that a total outage raises no event alert, so the first signal may be
builders at the desk.

### 8. Close

| Step | What was done | Result |
| --- | --- | --- |
| **Close AI access now** | Reason "close-out drill" | Event **Ended**. Next prompt: *"event closed. The build window for Rehearsal build night has ended, so AI access is off. Your code is safe in your team repo."* |
| Grace, then cut-off | Grace shortened to 2 minutes for the rehearsal (1 hour by default) | 20:53: 8 builder sign-ins revoked; repositories archived (**Read-only, offer open**); both databases copied (**Copy offered**) |

### 9. After the event (close-out)

| Step | What was done | Result |
| --- | --- | --- |
| Leaders ask to move repositories | **Move it to my GitHub account** (Leah, Hana) | **Moving to the leader**, *Moves on … unless cancelled*; every member emailed *"Lamplight's repository moves to leah-builds Mon 30 Nov at 8:53 pm"* |
| A move is disputed | **Close report** → Harbor → **Cancel the move** | Back to **Read-only, offer open**. Nobody emailed (gap 3) |
| A member keeps the data | Maya: **Download the database** | 1 KB encrypted-at-rest copy downloaded; the same link a second time: refused (single use) |
| Close report | Read it; **Export as CSV** | **No failures** · *0 of 2 teams finished*. App removal (14 days) and database deletion (30 days) are scheduled with dates; not waited for |

### 10. Tear-down

Stopped every process, removed the compose volume, deleted the `pc-e15s1-team-*` namespaces and,
in `pathcreators-gateway`, the event's ListenerSet, Certificate and TLS secret
(`apps-<event id without dashes>`). Nothing of the rehearsal is left on `pc-e01s2`.
`scripts/runbook/stack.sh down` now does all of this itself (see below), and also removes the
copied database owner URL from `.run/runbook/worker-secrets/`.

## Corrections made to the runbook

1. Members join as participants: builders must tick **I'll build with Claude Code**
   (timeline: open registration; support playbook quick lookup).
2. The intake reminder doesn't chase GitHub invitations; only **Resend invite** does.
3. Intake reminders go out only at 7 and 2 days before, once each: the runbook no longer
   suggests sending one early. One team's token or request allowance needs the platform team;
   a team on the defaults already has the most money the spend cap allows, so more money means
   raising the cap for every team. Marked **Before the first real event**.
4. **Capacity not checked** is expected until an admin enters upstream limits; added to the
   platform-readiness check.
5. **Setup failed** with a platform error needs the platform team before **Retry**; automatic
   retries finish the job without another press.
6. Outage page: who gets which alert, and that a total outage may show first at the help desk.
7. After **Cancel the move**, tell the team yourself.
8. Wording: builders see "build window" where the event page says "AI access"; the runbook
   quotes both.

## Product gaps found (not fixed: outside this story's zone)

1. **A total AI outage raises no event alert, and one-event managers hear nothing.** When every
   upstream is down, the gateway answers `capacity_busy` (recorded with outcome
   `capacity_busy`, `backend/src/pathcreators/gateway/proxy/service.py:323`), which is not in
   `ERROR_OUTCOMES` (`backend/src/pathcreators/alerts/rules.py:52-54`), so `gateway_errors`
   never fires. The platform `upstream_unhealthy` alert goes only to admins and every-event
   managers, by email. *Suggested fix:* count `capacity_busy` as an error when its attempts all
   failed (or when no upstream is healthy), or also deliver platform upstream alerts to the
   managers and chat channel of every event whose AI access is open.
2. **Help request context says the app is deployed when only its address exists.**
   `backend/src/pathcreators/help/context.py:91` sets `deployed` from `app_url`, which the
   `web_address` part sets before any deploy; the inbox then shows the URL as the app.
   *Suggested fix:* derive `deployed` from the latest successful deployment record.
3. **No email when a repository move is cancelled.** Members are emailed when the leader asks
   (`transfer_notice`) but not when it is cancelled (`cancel_transfer`,
   `backend/src/pathcreators/orchestrator/framework/close_requests.py:120`). *Suggested fix:* a
   `transfer_cancelled` email to every member, naming who cancelled.
4. **Some console times use the browser's time zone, not the event's.** The close report's
   *Moves on …* (`frontend/src/features/console/panels/close-report.tsx:183`) and the AI
   request log (`frontend/src/features/console/panels/ai-routing.tsx:65`) showed 23:53 and
   11:49 PM for 20:53 and 20:49 event time. *Suggested fix:* format with the event's time zone
   as the other panels do.

Smaller ones: the event page doesn't show the registration link to share; the intake reminder
and per-team budget changes have no console button (E12.S2 covers the budget).

## How to run it again

```sh
scripts/runbook/stack.sh up
cd backend && set -a && . ../scripts/runbook/rehearsal.env && set +a
export PATHCREATORS_SECRETS_DIR=$PWD/../.secrets
for phase in platform setup teams readiness; do
  uv run --frozen python ../scripts/runbook/rehearse.py $phase
done
# `environments` shows the setup; `retry` presses Retry. Once both teams show
# Waiting for the repository:
for phase in repos chase builders support outage recover close; do
  uv run --frozen python ../scripts/runbook/rehearse.py $phase
done
# wait for the grace period, then:
uv run --frozen python ../scripts/runbook/rehearse.py report
uv run --frozen python ../scripts/runbook/rehearse.py after
node ../scripts/runbook/screens.mjs closed     # optional screenshots
cd .. && scripts/runbook/stack.sh down
```

`stack.sh down` is a full tear-down. It stops the gateway, the worker, the stack (`just reset`,
which also removes the `pc-e15s1-postgres-data` volume) and the fakes. Then, with
`kubectl --kubeconfig .run/runbook/pc-e01s2.kubeconfig --context k3d-pc-e01s2`, it deletes the
namespaces labelled `pathcreators.io/test-run=pc-e15s1`, the ListenerSet and Certificate
labelled `pathcreators.io/event=<event id from .run/runbook/rehearsal.json>`, and the secret
`apps-<event id without dashes>-tls` in `pathcreators-gateway`. To restart only the worker
mid-rehearsal, use `stack.sh restart-worker`.

`builders` needs AI access to be open (the event is created to open 12 minutes after `setup`).
