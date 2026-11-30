# Pilot harness design (E15.S2)

The harness drives the synthetic team of the [pilot plan](plan.md) through the real product
and records M-1 … M-9. The code is in `backend/tests/pilot/`.

## 1. Shape

```text
 personas.py ──► journey.py ──────────────► the product (API, gateway, orchestrator, close policy)
 (who)           (what they do, in order;        │ writes its own records
                  compressed time; incidents)    ▼
                       │                     platform database
                       ▼                         │
                 timeline.py ───────────┐        │
                 (client-side facts)    ▼        ▼
                                     metrics.py (one collector per metric)
                                          │
                                          ▼
                                     report.py ──► docs/pilot/results/<run>.json + <run>.md
```

The two halves are deliberately separate:

- **The journey** knows the personas and the stand-ins. It changes with the tier: the
  in-process smoke run now, the stack and `pc-e01s2` in T2, real people at go-live.
- **The collectors** know only the platform database and a timeline file. They are the same
  code for all three tiers. `python -m tests.pilot.collect` runs them against any database, so
  T2 and the real pilot don't depend on the smoke run's fixtures.

## 2. Modules

| Module | What it is |
| --- | --- |
| `personas.py` | Lena, Maya, Daniel, Grace; observers Sam and Amal; intake answers, device, GitHub login, what each persona tests |
| `timeline.py` | The client-side record: milestones (the real moment of each compressed jump), steps (persona, phase, ok or error), installs (M-2 checkpoints), external accounts (M-3), egress hosts, probes (M-5), incidents (injected, detected, resolved), observer notes. Saved and loaded as JSON. |
| `metrics.py` | `collect(db, event_id, timeline, as_of=…)` returns one `MetricResult` per metric (value, target, pass/fail/tracked, method, evidence). The pure rules (window rebuilt from audit entries, quota limits rebuilt from `quota.changed`, what "accepted" means) are separate functions with unit tests. |
| `report.py` | The JSON (everything, including the timeline) and the Markdown summary (metric table, how each was measured, schedule, installs, incidents, observer notes, failed steps). The overall verdict is PASS / FAIL / INCOMPLETE. M-6 is tracked and never fails. |
| `collect.py` | A CLI that runs the collectors read-only against a database URL read from a file, and writes the results |
| `journey.py` | The scripted journey in compressed time, in process (the smoke run): `run_compressed_pilot(world)` |
| `test_pilot_smoke.py` | Runs the journey and the collectors, asserts every metric and the files. Part of `just test` (about 10 s). |
| `test_metric_rules.py` | Unit tests of the collectors' rules and the files (no database) |

## 3. Compressed time

There is no global clock to move in the product. The harness uses the test suite's own
techniques ([plan §4.2](plan.md#42-how-time-is-compressed)):

- create the event 2 days ahead;
- jump to a milestone by moving the event's times **to now** (never earlier) and recording
  the moment in `timeline.milestones`;
- move the orchestrator's injected clock for the close policy's timers;
- call the close job with `now` and no grace;
- shorten the device poll interval, so token timestamps stay real.

The collectors prefer milestones over the event row, so "before build time" means before the
moment the harness started build time.

## 4. What the smoke run proves (T1)

`test_pilot_smoke.py` runs the whole journey in process, through production code paths:

- **The API:** each persona has their own browser session, address and email-code sign-in.
  The run covers registration, invites, the builder flag, intake with GitHub checks, the
  project summary, the intake summary, approval, the repository, readiness, help, alerts, the
  window close, the database download, the repository transfer and the close report.
- **Platform setup:** the admin API stores two pool keys (encrypted) and registers two
  upstreams with declared limits.
- **The AI gateway**, built by its own factory with its database-backed defaults: the access
  pipeline, quotas, metering into `ai_usage_records`, token-network sightings, and failover
  across tiers. A second replica is the token-sharing sighting.
- **The orchestrator:** the real namespace part (in-memory Kubernetes API), the real database
  part (a teams Postgres stand-in with a non-superuser admin), the real repository part
  (fake GitHub), and the six real close-policy steps (`pg_dump` copy included).
- **The worker's jobs, called directly:** `close_due_events`, `alerts.evaluate`, outbox
  draining.
- **The operator command** for quotas, run as a process.

It then runs all nine collectors and writes both files. Every metric meets its target (M-6
tracked), and the collectors' evidence matches what the journey did:

- 2/2 builders served before build time;
- a failed-over upstream;
- both probes refused;
- Grace listed as having no GitHub username;
- every close step due and finished within 24 h;
- the namespace gone.

A recorded run is in [results/](results/).

Stand-ins in the smoke run that T2 replaces: the installer and Claude Code (the device flow
and the first gateway reply stand in for them), the design gateway, Miro, the web address part,
and the deploy workflow (so the broken-build incident is "not injected").

## 5. What T2 adds

T2 waits for E11.S3, E14.S6 and E15.S1. It keeps the collectors and the timeline format, and
replaces the journey's stand-ins:

1. **Stack.** Run on the shared k3d `pc-e01s2` (namespaces `pc-e15s2-*` only, deleted at the
   end), or `just up` with `COMPOSE_PROJECT_NAME=pc-e15s2` and ports 59700–59719:
   - `PC_POSTGRES_PORT=59700`, `PC_REDIS_PORT=59701`, `PC_MAILPIT_SMTP_PORT=59702`,
     `PC_MAILPIT_UI_PORT=59703`, `PC_API_PORT=59704`, `PC_WEB_PORT=59705`;
   - gateway 59706, design gateway 59707, fake Anthropic 59708 and 59709, fake GitHub 59710,
     fake Mobbin 59711, fake Miro 59712, egress trap 59713.

   Use the short settings from [plan §4.2](plan.md#42-how-time-is-compressed) item 4.
2. **Creator install and Claude Code**, as in `tests/db/test_creator_demo.py` and the E13.S1
   close demo:
   - the built `creator`, `creator login` approved through the browser, `creator setup --yes`;
   - the real `claude -p` against the scripted fake Anthropic upstream;
   - sealed: a throwaway HOME, `HTTP(S)_PROXY` at an egress trap that must stay empty.

   Device timing: Daniel with the real `install.sh` in an Ubuntu container (from
   `cli/release/device-matrix.sh`), Maya with `install.ps1` under PowerShell 7 (as
   `cli/release/pipeline.sh verify` runs it). Each install's checkpoints go in
   `timeline.installs`.
3. **The design gateway** with the fake Mobbin, called by Claude Code over MCP
   (`tests/design_gateway/test_claude_code_design.py`). A design-quota probe is added to M-5.
4. **Miro** with the fake Miro API, so Grace's journey includes the team board.
5. **Deploy and the broken build** on `pc-e01s2`:
   - the template's own workflow run by `tests/fakes/actions`, as in
     `tests/db/deploy/test_push_to_live.py` (run with `PATHCREATORS_TEST_KUBECONFIG` and its
     `pc-e07s4` naming changed to `pc-e15s2`);
   - first a good push, then the fake-secret push and a failing rollout.
6. **Browser steps** for Lena, Grace and Sam with Playwright against the stack, following
   `frontend/e2e/readiness-demo.spec.ts`: sign in through Mailpit, the intake wizard, the team
   page checklist, the console. Each browser step is also logged as a timeline step.
7. **Incidents on a stack:**
   - outage: stop the primary fake upstream's process;
   - quota: the CLI against the stack's database;
   - token sharing: the same token from several source addresses through the gateway's
     trusted-proxy path;
   - help: **Get help** and `creator doctor --send`;
   - alerts: delivered to Mailpit and the fake chat webhook, as in `test_alerts_demo.py`.
8. **Collect:** port-forward the platform database (or use the compose one), then:

   ```text
   uv run python -m tests.pilot.collect --event <id> --run t2-<date> \
     --database-url-file <owner-url-file> --timeline <run>.timeline.json --out ../docs/pilot/results
   ```

   Run it again with `--as-of` after the close-policy steps (with keep-days 0 they fall due at
   once). Scrape the gateway's `/metrics` before and after for M-5's denial counts.
9. **Runbook:** each incident's response follows E15.S1's runbook, and any gap is a retro item.

### 5.1 How T2 was run (2026-11-30, this Mac)

§5 was the plan. What ran, and where it differs:

| Piece | Module | What it is |
| --- | --- | --- |
| Full run, local | `full.py`, `test_pilot_full.py` | The smoke journey's phases with real processes: the AI gateway (design gateway inside) as a `uvicorn` process, two fake Anthropic upstream processes (the outage stops the primary's), the fake Mobbin, an egress trap; the API served on a real port; the built `creator` and the real `claude` CLI per builder in a sealed HOME; the fake Miro over HTTP; the operator commands as processes. Opt-in: `PC_PILOT_FULL=1`. |
| Deploys and the broken build | `deploy_phase.py` | Only with `PATHCREATORS_TEST_KUBECONFIG`: a short-lived k3d local staging (`pc-e15s2`, ports 59320–59323, deleted after) instead of `pc-e01s2`, which doesn't exist on this Mac. The template's workflow via `tests/fakes/actions`: good push live, leaked token stopped by the scan, a version whose migration step crashes rolled back, then a fixed push live. |
| Installers (M-2) | `time_installers.sh` | `install.sh` in an Ubuntu 24.04 container and `install.ps1` under PowerShell 7 on this Mac, against a `just release-dry-run` release. The timings are added in front of each builder's Creator sign-in (`PC_PILOT_INSTALLERS`). |
| DigitalOcean staging | `staging.py` | The URL-pointable phases against real staging, a Creator built with the staging address, real Claude Code through the public gateway to staging's mock upstream; metrics by the same collectors, piped into the API pod (`kubectl exec -i … python -`, read only). |

Not done as planned: the browser steps with Playwright (the personas use the API; the key
flows' browser and accessibility suites are E11.S3's), Mailpit on the local run (in-memory
mailbox), and the orchestrator's namespace part during the environments phase (in-memory
Kubernetes API; the deploy phase uses the cluster).

```sh
backend/tests/pilot/time_installers.sh .run/release-dry-run/storage "$PWD/.run/pilot/installers.json"
PC_STAGING_CLUSTER=pc-e15s2 PC_STAGING_API_PORT=59320 PC_STAGING_REGISTRY_PORT=59321 \
  PC_STAGING_HTTP_PORT=59322 PC_STAGING_HTTPS_PORT=59323 PC_STAGING_DOMAIN=pc-e15s2.localtest.me \
  scripts/local-staging.sh up                          # optional: the deploy phase
cd backend
PC_PILOT_FULL=1 PC_PILOT_RESULTS_DIR=../docs/pilot/results \
  PC_PILOT_INSTALLERS=$PWD/../.run/pilot/installers.json \
  PATHCREATORS_TEST_KUBECONFIG=$PWD/../.run/k3d-pc-e15s2.kubeconfig \
  uv run pytest tests/pilot/test_pilot_full.py -s     # with the same PC_STAGING_* exported
uv run python -m tests.pilot.staging --domain staging.pathcreators.estephanbe.com \
  --mailpit http://127.0.0.1:59330 --kubeconfig ../.run/kubeconfig-pc-staging
```

On this Mac, Docker's disk was 92 % full (shared), so k3s put the nodes under disk pressure and
evicted the gateway. The run's nodes got lower eviction thresholds
(`/etc/rancher/k3s/config.yaml`: `eviction-hard=imagefs.available<2%,nodefs.available<2%`,
then a restart of the two node containers). See the retro's fix list.

## 6. Safety

- No fixed ports in tests: the smoke run is entirely in process. The fake GitHub binds port 0.
- No secret values anywhere:
  - pool keys and the pepper are generated per run and never reach the timeline or results;
  - the results files are checked for key and token shapes before committing;
  - `collect.py` reads its database URL from a file, never from the command line.
- Nothing leaves the machine. The upstream router answers only `api.anthropic.com`, in memory,
  and records any other host as egress (M-3 fails if there is any).
- The smoke run disables other tests' upstreams while it runs, then restores them. It always
  disables its own afterwards: they point at `api.anthropic.com`, and a later test must never
  route to them.
