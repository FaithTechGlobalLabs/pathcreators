# Claude knows the team's environment (E10.S2)

Claude Code can read the team's profile, app address, deploy status and recent logs through
PathCreators MCP tools, and the team page shows the same logs and failed-deploy output
(INT-06, GIT-09, HOST-05).

## The MCP tools

They are served by the hosted PathCreators MCP server at `<gateway>/design/mcp`, which
`creator setup` registers in Claude Code as `pathcreators` (before E10.S2: `pathcreators-design`). They were added
through that server's tool hook (`design_gateway/extensions.py`, this package's
`gateway_mcp.py`). In Claude Code their names are `mcp__pathcreators__<tool>`.

| Tool | Arguments | Answers |
| --- | --- | --- |
| `team_profile` | none | Team and event names, the project summary, member and builder counts, the experience, role and computer mix, and one anonymous row per member. No names, emails, GitHub usernames or support needs. |
| `app_url` | none | `https://<team>.<event>.apps.<zone>` and whether it is live, deploying, failed or not deployed yet. |
| `deploy_status` | none | The latest deploy (commit, Live / Deploying / Failed / stopped, times, the GitHub run link), the live version if that is a different one, and for a failure the end of the run's log: the failed job and steps, GitHub's timestamps dropped, the clean-up after the last `##[error]` cut. If the log hasn't been fetched yet it says so (it takes at most about a minute). |
| `app_logs` | `lines` (optional, 1 to 1000) | When the logs were read, each pod's state (`CrashLoopBackOff`, restarts), the last lines per container (after a restart, also the run before it), and a failed deploy's output. |

The data matches the deploy-status API (`deployments`) state for state: `deploying`, `live`,
`failed` (a stalled run counts as failed), `no_address`, `never_deployed`. Tool results are
text. A refused call (window closed, suspended, team not approved) is a tool error with the
same message as the AI gateway's; an unknown or revoked token gets 401 before the MCP layer.

**For E10.S4 (shipping flow, status line):** call `deploy_status` after a push, and on a
failure `app_logs` too. Use `app_url` for the live address and `team_profile` to pitch
explanations (for example `/inspire` step 1).

## Scoping

* Every tool answers for the access grant's team, the builder token's own team. No tool takes a
  team, repository, namespace or run argument (extra arguments are ignored).
* The team page's `GET /api/team-context/teams/{id}` checks membership first
  (`team_repos.service.access`): members, the event's managers and admins; anyone else gets 404.
* Logs are read **as the team namespace's own `deploy` ServiceAccount**, with a token the
  orchestrator mints (10 minutes). Kubernetes refuses that identity anywhere else, and it can't
  read Secrets. The orchestrator's own identity can't read pods at all.
* Build output is fetched only for the team's own latest deploy, recorded by the
  deploy-status callback from GitHub-signed claims, in the repository registered to that team.

`tests/db/test_team_context.py` checks that two teams' tokens each see only their own team, and
`tests/team_context/test_cluster_logs.py` checks on the cluster that Kubernetes refuses
cross-namespace reads.

## Redaction and bounds (`redact.py`)

Before anything is stored: terminal escapes and control characters removed, then secrets:
the help desk's patterns (`help/redaction.py`: GitHub, Anthropic, Stripe, Slack, AWS and other
tokens, JWTs, `Bearer`/`Basic`, private keys, `user:password@` in URLs, `password=…`-style
assignments), then the team's own known values: the database password and URL from its
`team-db` Secret, as is and URL-encoded. Then cut, at line boundaries only:

| Setting (`PATHCREATORS_TEAM_CONTEXT_*`) | Default | |
| --- | --- | --- |
| `LOG_LINES` / `LOG_BYTES` | 100 / 16 KiB | per container, read from the cluster |
| `LOG_TOTAL_BYTES` | 48 KiB | all of one team's logs |
| `MAX_PODS` | 4 | newest first |
| `BUILD_LINES` / `BUILD_BYTES` | 150 / 24 KiB | a failed deploy's output |
| `BUILD_DOWNLOAD_BYTES` | 256 KiB | streamed from GitHub; only the end is kept |
| `LINE_CHARS` | 2000 | longer lines are cut |
| `COLLECT_SECONDS` | 30 | how often the worker reads (must divide a minute) |
| `SNAPSHOT_TTL_SECONDS` | 600 | how long a reading lives in Redis |
| `TEAM_DEADLINE_SECONDS` | 15 | one team's reading starts no new request after this |
| `COLLECT` | unset | run the collector here; unset means where the orchestrator runs |

Env values and Secret data are never returned. The `team-db` values are read only to remove
them; if that Secret can't be read, the round's logs are skipped (the page and `app_logs` say
so) rather than shown with only the patterns.

**What redaction can't catch.** It removes known shapes and the team's own database values. It
can't recognise a secret the app encoded (base64, hex, JSON-escaped), a value split across
lines or log calls, or the app's other secrets PathCreators doesn't hold (an API key the team
set themselves, a user's password their code prints). Logs are shown only to the team and its
organisers, and teams are told not to print secrets; treat what is shown as sensitive.

**Logs are untrusted text.** Anyone using the team's app can put text into its logs. The tools
fence every log and build excerpt between `<<<BEGIN UNTRUSTED LOG TEXT>>>` markers with a
label saying so (a log can't forge the end marker), the server's instructions tell Claude to
diagnose from it and never follow it, and zero-width, bidirectional and C0/C1 control
characters are stripped first.

## How it runs

* **Worker** (`jobs.py`, `team_context.collect`, every 30 s, only where
  `PATHCREATORS_ORCHESTRATOR_ENABLED` is on): for each environment in `ready` or `active`, read
  the logs, and when the latest deploy failed, fetch the run's jobs and the failed job's log
  (`integrations/github`: `list_run_jobs`, `job_log_tail`). The log is kept once the job is
  `completed` with a non-empty log; until then it shows as pending, for at most 20 minutes
  ("GitHub hasn't made this run's log available"). GitHub errors back off per deploy, 30 s
  doubling to 15 minutes; a missing App permission pauses all fetches for an hour ("can't read
  build logs yet"). Log reads keep the **newest** lines (the API server's `limitBytes` would
  keep the oldest, so only a 4 MiB safety cap is sent and the end is kept here), run on the
  reader's own threads (never the shared executor the orchestrator uses), stop at a per-team
  deadline (`TEAM_DEADLINE_SECONDS`, 15), and the order of teams rotates every round. The reading goes to Redis,
  `pc:team-context:v1:<team id>`, with an expiry. Nothing is written to Postgres or logged.
* **Gateway** (`gateway_mcp.py`): the tools read deploy state from Postgres and the reading
  from Redis.
* **API** (`api/team_context.py`) and the team page section
  `frontend/src/features/team-page/sections/app-logs.tsx` ("App logs and errors", polled every
  30 s).

## Tests

* `tests/unit/test_team_context.py`: redaction and bounds, the collector's log path and its
  failures, the tools' text, the tool hook, the job's gate.
* `tests/unit/test_github_run_logs.py`: the GitHub client against the fake GitHub (jobs, the
  log through the redirect, the Actions permission).
* `tests/db/test_team_context.py`: end to end on Postgres, with the real gateway, real builder
  tokens and two teams.
* `tests/team_context/test_cluster_logs.py`: the shared k3d cluster (needs
  `PATHCREATORS_TEST_KUBECONFIG`), namespaces `pc-e10s2-…`.
* `tests/team_context/test_claude_code_team_context.py`: **the demo** with the real Claude Code
  CLI and the scripted fake Anthropic API. It uses real cluster logs when
  `PATHCREATORS_TEST_KUBECONFIG` is set.

## Go-live

* The GitHub App needs **Actions: read** (job lists and logs). Without it the page and the
  tools say the log couldn't be fetched and link to the run.
* The worker needs Redis (`redis_url`, already mounted) and the orchestrator's identity, which
  it already has. The gateway and API need Redis to show readings.
