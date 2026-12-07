# Creator, the branded terminal (E06.S6)

Builders type `creator` and land in a FaithTech-branded Claude Code session that knows their
team. Creator is a launcher: it runs the official, unmodified Claude Code and adds FaithTech
configuration only through Claude Code's supported extension points
([ADR-009](../adr/ADR-009-creator-branding.md)). Requirements: CRT-01 … CRT-09, and INS-03,
INS-07, INS-08, INS-09 where setup and updates touch them.

## What happens when a builder types `creator`

1. **Pre-flight** (`cli/internal/launch/preflight.go`, CRT-02). One check per line, and each
   problem gets one next step on its own line:

   | Check | Fails (no launch) | Warns (launches) | Fixes itself |
   | --- | --- | --- | --- |
   | `claude` | Claude Code missing → `creator setup --install-claude-code` | | |
   | `signin` | no sign-in, or it ended → `creator login` | | |
   | `status` | server refuses the token → `creator login`; server unreachable and nothing cached → `creator doctor` | server unreachable, cached status used | |
   | `window` | not open yet (opening time); closed ("event closed", work is safe, `git push` still works) | under 30 minutes left | |
   | `access` | team not approved / not a builder → team page | | |
   | `budget` | AI budget used up → Get help on the team page | 80 % or more used; not set up yet | |
   | `gateway` | AI gateway unreachable → `creator doctor` | | |
   | `plugin` | | can't update (old version kept), or none offered | downloads the event's pinned version |
   | `skill` | | a FaithTech skill missing from the plugin | |
   | `repo` | | repository not created yet (team page), or not on this computer (`creator setup` clones it, E07.S3) | finds the clone: the current folder, then where the team-repo step keeps it (`creator repo folder`, setup's record, `~/PathCreators/<name>`) |

   When the launch stops, only the line that stops it is shown.
2. **Banner** (CRT-01): team, event, time left tonight, AI budget used, a purpose line and the
   attribution "runs Claude Code". Printed on stderr in Creator's own frame (Claude Code's own
   header still shows below it). Colour only in a terminal and never with `NO_COLOR`.
3. **Launch**: `exec claude --plugin-dir <pinned plugin> --settings <session settings>` in the
   team repo. Arguments after `--` go to Claude Code (`creator -- --continue`). The demo measures
   0.2 s from `creator` to Claude Code's first event; the CRT-01 limit is 5 s.

The session settings file (`<cache>/pathcreators/session-settings.json`, 0600) is passed with
`--settings`, so the builder's own `~/.claude` files are not touched:

| Key | Value |
| --- | --- |
| `apiKeyHelper` | `<creator> token` (the builder token, never an upstream key) |
| `env.ANTHROPIC_BASE_URL` | the gateway the server vouches for (`/api/gateway/client-config`) |
| `statusLine` | `<creator> statusline`, refresh 30 s |
| `outputStyle` | `faithtech:FaithTech`, or `faithtech:FaithTech Experienced` when the intake says "experienced" |
| `companyAnnouncements` | "Welcome, Maya. Team Lamplight is building tonight. Before you build: who is this for, and why does it matter to them?" |
| `spinnerTipsOverride` | `/team-status`, `/help-me`, the purpose question |

It sets nothing that restricts Claude Code's sign-in (`forceLoginMethod`, `allowedProviders`,
managed settings): `/login` stays available, and a test checks this.

## The status line and its data (CRT-03)

`GET /api/creator/session` (builder token) answers with the team, the event window, the AI
budget, the last deploy and app address, the builder's skill level and project summary, and the
plugin version pinned for the event. It costs two small queries and writes nothing
(`backend/src/pathcreators/creator_session/`).

Creator keeps the answer in `<cache>/pathcreators/session.json`. The banner, the pre-flight, the
status line, the hooks and `/team-status` all read it there. The server is asked **at most once
a minute** per computer (or `max_age_seconds` if the server sets more):

- a lock file means only one process asks when the cache runs out, so two terminals and the
  status line refreshing together still make one request;
- the entry is keyed on the server and the sign-in (a SHA-256 prefix of the token, never the
  token), and `creator login`, sign-out and `uninstall` delete it, so one builder's team never
  shows for another on a shared computer;
- the server's `max_age_seconds` is capped at 10 minutes on the client;
- a failure is remembered for the minute too, so an unreachable server isn't asked on every
  refresh, and the last good status is shown marked "as of N m ago";
- time left is worked out locally from the window's close time (corrected for the laptop's
  clock skew), so the status line counts down between requests.

Status line: `PathCreators · Team Lamplight · AI budget 34% used · 2 h 50 m left · ✓ app live:
https://lamplight.beirut.apps.example · runs Claude Code`. The deploy part (E10.S4) is the
last deploy and the app's address: `✓ app live: <url>` (green), `going live…: <url>`
(yellow), `✕ last change didn't go live (the one before is still up): <url>` (red; the session
answer's `deploy.live_sha` says something is live), `✕ first deploy didn't go live (nothing is
live yet): <url>` (red, `live_sha` null), `not live yet: <url>` before the first deploy, nothing
before the address exists. Colour only in that
part, never colour alone, off with `NO_COLOR`; control characters from the server are dropped.

## The FaithTech plugin (`creator-plugin/`, CRT-04, CRT-05)

| Component | What it does |
| --- | --- |
| `output-styles/faithtech.md` | the FaithTech voice for new builders: purpose first, plain words, say what you'll do, explain after, hand back control |
| `output-styles/faithtech-experienced.md` | the same values, terse |
| `hooks/hooks.json` → `creator hook session-start` | welcome by first name, team, time and budget; the purpose question (reflecting the team's project summary); guidance for the builder's skill level; names the faithtech skill so Claude loads it from the first turn (E09.S2) |
| `hooks/hooks.json` → `creator hook prompt` | every 8 prompts or 45 minutes, a gentle purpose reminder; once each, a note at 30 and 10 minutes left and when the AI budget is nearly used |
| `hooks/hooks.json` → `creator hook session-end` | the stop time for the session log |
| `skills/team-status` | `/team-status`: team, time left, AI budget, live app, repository, team page |
| `skills/help-me` | `/help-me`: sends a help request with the doctor report (E11.S2's API, as `creator doctor --send`), then shows how else to reach a person and recent session times. Only the builder can start it (`disable-model-invocation`) |
| `skills/pathcreators-guide` | a quick reference (time, AI budget, saving, getting help) that points to the FaithTech skill |
| `skills/faithtech` | the FaithTech skill (E09.S1), bundled from `skill/faithtech/` at packaging time: the step-by-step guide from idea to live app. Setup also allows Claude to read its topic files (`Read(/<Creator's folder>/plugins/faithtech/skills/**)`). See [faithtech-skill.md](./faithtech-skill.md) |

The hooks run `creator`, so they work the same on every OS and in plain `claude`, and read the
shared status cache. They stay silent (exit 0, no output) unless there is a live status
(fetched within the minute without error), the event window is open, and the session's folder
is inside a clone of the team repository (`launch.InScope`). So plain `claude` in another project,
after the event or offline, is left alone. The stop time is logged only for Creator sessions.
`hook-state.json` is read and written under a lock file.

**Command names.** CRT-04 lists `/status`, but that is Claude Code's own command and a plugin
can't take it over (ADR-009 finding 1, re-checked with Claude Code 2.1.332: `/status` answers
"isn't available in this environment"). Plugin *commands* also don't answer to their short name
(`/help-me` only worked as `/faithtech:help-me`), while plugin *skills* do. So both are skills:
`/team-status` (also `/faithtech:team-status`) and `/help-me` (also `/faithtech:help-me`).

**`/help-me` and E11.S2.** `/help-me` runs `creator help-me --send`, which reuses
E11.S2's `POST /api/help/creator` path from `creator doctor --send` (scrubbed report, builder
token removed). It always exits 0 inside Claude Code, so a failed send shows its reason and the
other ways to get help. The builder's own words can't be passed in safely (a skill's shell
command can't take free text), so the request carries a fixed message and Claude offers to
help while they wait.

### Packaging, versions and pinning (CRT-06)

`creator-plugin/package.sh [out-dir]` builds `faithtech-plugin_<version>.tar.gz`
reproducibly, keeps older bundles, rewrites `SHA256SUMS` (`version <this version>` plus a line
per bundle) and signs it with the Creator release key. If `skill/faithtech/SKILL.md` exists, it is
bundled as `skills/faithtech`, with the plugin's version written into its frontmatter
(`metadata.version`) and without `OUTLINE.md` ([faithtech-skill.md](./faithtech-skill.md)). The API serves the folder
(`PATHCREATORS_CREATOR_PLUGIN_DIR`) at `/api/creator/plugin/download/<file>`, but only files
listed in `SHA256SUMS`.

Which version an event gets: `PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS` (`{"<event id>":
"<version>"}`), else `PATHCREATORS_CREATOR_PLUGIN_VERSION`, else the channel's signed version
line. A per-event column on the Event entity would be cleaner; it belongs to the domain-events
zone (E09 adds `skill_version` there).

On the computer, Creator keeps the pinned copy as a local plugin marketplace:
`<config>/pathcreators/plugins/` holds `.claude-plugin/marketplace.json` (marketplace
`pathcreators`) and `faithtech/`. Before unpacking, Creator checks the signature on
`SHA256SUMS` and the bundle's checksum. It unpacks only plain files and folders inside the
target, checks the unpacked manifest's version, then swaps the folder in two renames.

### Plain `claude` (CRT-08)

The setup step `faithtech-plugin` (order 50) installs the pinned copy and adds two supported
keys to Claude Code's user settings:

```json
"extraKnownMarketplaces": {"pathcreators": {"source": {"source": "directory", "path": "<config>/pathcreators/plugins"}}},
"enabledPlugins": {"faithtech@pathcreators": true}
```

Claude Code loads plugins from a local-path marketplace in place, so plain `claude` uses the
same copy the pre-flight keeps at the pinned version. A Creator session passes `--plugin-dir`
for the same folder, and Claude Code loads it once (checked: one `SessionStart` hook run). The
gateway part of parity (`apiKeyHelper`, `ANTHROPIC_BASE_URL`) is the `claude-settings` step's.

Plain `claude` gets no status line: setup would have to write `statusLine` into the
builder's user settings, replacing one they may have chosen, so only Creator sessions show it
(ADR-009 finding 2). `/team-status` works in both.

Like `claude-settings`, the step records every change (`setup-state.json`, entry
`faithtech-plugin`). Undo restores each key unless the builder changed it since, removes the
objects it created, and removes the plugin folder. `creator uninstall` without a record
recognises Creator's marketplace and removes only that. A server that offers no plugin leaves
nothing to do.

Parity is checked three ways:

- `creator doctor` → **FaithTech plugin and skill**: at the pinned version, skills present,
  and plain claude loads it;
- **Claude Code settings**: the gateway and the helper;
- the demo test runs plain `claude` and checks the gateway, the plugin and the skill.

### The PathCreators MCP server (E10.S1, E10.S2, INS-05)

The gateway's hosted MCP server carries design inspiration (Mobbin, E10.S1) and the team's
environment (profile, app address, deploy status and logs, E10.S2). The setup step `design-mcp`
(order 35, after sign-in) registers it with Claude Code's own command, in user scope so plain
`claude` gets it in every folder:

```sh
claude mcp add-json --scope user pathcreators \
  '{"type":"http","url":"<gateway>/design/mcp","headersHelper":"<creator> mcp-headers"}'
```

`claude mcp add --transport http` can only store fixed headers, which would put the builder
token in `~/.claude.json` in plain text. `add-json` registers the same HTTP server with a
`headersHelper`: Claude Code runs the hidden `creator mcp-headers` on connect, which prints
`{"Authorization": "Bearer <token>"}` from the keychain. The URL is the AI gateway the server
names (checked like `claude-settings`) plus `/design/mcp`. No Mobbin credential reaches the
device (DES-01).

`creator mcp-headers` hands the token only to the design gateway. Claude Code tells a
headersHelper which server it is connecting to in `CLAUDE_CODE_MCP_SERVER_URL` (and
`CLAUDE_CODE_MCP_SERVER_NAME`); this was read from Claude Code 2.1.332's own headersHelper call,
not assumed. The helper prints nothing, and exits 1 with a message on stderr, unless that URL is
the design server setup registered (its record), or, with no record, the gateway the server names
plus `/design/mcp`. So another MCP server that reuses the helper never gets the token. What this
doesn't stop: a program already running as the builder can set the variable itself, but such a
program could equally run `creator token`, so the check adds no new exposure.

The step records what it did (`setup-state.json`, entry `design-mcp`); undo runs `claude mcp
remove` and puts back a server of the builder's own under that name, unless it changed since.
`creator uninstall` without a record removes the entry only if it runs a creator's
`mcp-headers`. Until E10.S2 the server was registered as `pathcreators-design`: setup and
uninstall remove a creator-made entry of that name (one the builder made is left alone), and
`creator doctor` warns while one is there. `creator doctor` → **Design inspiration (Mobbin)**
checks the registration and
asks `GET <gateway>/design/status` (the access checks plus searches left; spends nothing,
never calls Mobbin).

Tools appear in Claude Code as `mcp__pathcreators__search_screens`,
`mcp__pathcreators__search_flows`, `mcp__pathcreators__team_profile`, `…__app_url`,
`…__deploy_status` and `…__app_logs` (see `backend/src/pathcreators/team_context/README.md`).
The endpoint stays `/design/mcp`. The demo tests are
`backend/tests/design_gateway/test_claude_code_design.py` and
`backend/tests/team_context/test_claude_code_team_context.py`.

### Creator commands for inspiration and shipping (E10.S4, CRT-03, CRT-04)

**`/inspire <topic>`** (`skills/inspire`): Claude reads `docs/PLAN.md` and the page, searches
the design gateway (`search_flows` then `search_screens` for a journey, `search_screens` for one
screen; at most two searches), shows three to five picks with their Mobbin links, and suggests
two or three changes to the team's screen from the user's side, then offers to make the first.
Its `allowed-tools` are exactly the two design tools, so they run without a prompt. It says
what to do when the tools are missing (`creator setup`), the quota is used up, or the builder
is signed out. Inspiration only: never the apps' images, logos or words.

**Putting a change live** is a plain request ("commit and push my changes", "put it live"), not
a `/ship` command (CRT-04). The FaithTech skill's `ship.md` commits, asks, pushes to `main`,
then runs, in the background:

```sh
creator deploy-status --wait      # follows HEAD; or --commit <sha>; --timeout 10m
```

It reads `GET /api/creator/deploys` (builder token, `no-store`; the team page's view of the
deploys, `pathcreators/creator_deploys`) every 10 s and prints each change: waiting for the
deploy to start, going live, then `✓ Live: <sha> is live at <url>` (exit 0) or `✕ <sha> didn't
go live: …` with the run's message, the log link, what is still live and `gh run view <id>
--log-failed` (exit 1); exit 2 when still going after the timeout; exit 3 when it couldn't
check (PathCreators unreachable for the whole `--timeout`, not signed in, not in the
repository), which says nothing about the deploy: `ship.md` has Claude say it couldn't check.
Outages are ridden out until the timeout; a refused sign-in stops at once.

A deploy of a newer commit that contains the pushed one (GitHub skipped the queued run) counts:
when no deploy matches and one's commit isn't on this computer (a teammate pushed on top), it
runs `git fetch --quiet origin main` (20 s limit, at most once per request) and checks again
with `git merge-base --is-ancestor`. If what the address serves contains the commit, it is live,
even when a newer push failed or is still deploying (it says so). After 3 minutes with no deploy
it says where to look (or, if a newer push is deploying that it can't relate, to `git pull`).
When it ends it refreshes the session status (`Cache.Refresh`: asks now, keeps the last good
status marked old if that fails), so the status line shows the result at its next refresh. `creator deploy-status` alone prints the address and the
latest deploy; `--json` the raw answer.

**For E10.S2 (PathCreators MCP).** Its deploy-status tool should call
`creator_deploys.service.builder_deployments(db, team_id=…, user_id=…)` (the same
`TeamDeploymentsOut`), and its logs tool should return the failed step of `latest.log_url`'s run.
`ship.md` already tells Claude that PathCreators tools for deploy status and logs, if the session
has them, give the same answer; once they exist, name them there. The CLI stays for the
terminal and for sessions without the MCP server.

## `creator update` (CRT-06, INS-09)

It replaces the creator program with the release the server serves, through E06.S1's signed
channel (`cli/internal/update`):

1. `GET /api/creator/release` names the version the server serves.
2. `SHA256SUMS` must be signed by the trusted key, and its signed `version` line must be that
   version, so an older, validly signed release replayed into the folder is refused.
3. The binary for this OS/CPU must match its checksum.
4. Written next to the old program, the new one must run and report that version.
5. Then one atomic rename replaces the old program. On Windows the old one is first renamed to
   `creator.exe.old` and removed on the next update.

A served version older than this one is refused unless the builder passes
`--allow-downgrade` (versions compared as semantic versions; a development build's version is
never a downgrade). The plugin follows the same rule: Creator never replaces a newer plugin with
an older one, unless the event explicitly pins that older version
(`PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS`; the session answer says `event_pinned`).

Every failure leaves the old program as it was (tested: tampered binary, another key, a
replayed release, a binary of another version). After the update, it also brings the plugin to
the event's pinned version. Claude Code updates itself through Anthropic's channel; Creator
never touches it.

**Trusted key.** It is the key built into the binary (`-X
github.com/estephanbe/pathcreators/cli/internal/release.SigningKey=<base64 DER>`), set by every
build path: `cli/.goreleaser.yaml` and `cli/release/build-local.sh` (from the signing key) and
`cli/justfile` (`CREATOR_SIGNING_PUBLIC_KEY`, `CREATOR_SIGNING_PUBLIC_KEY_FILE`, or the local
development key in `.run/creator-release-key/`). Without one, `creator update`, the plugin setup
step and the pre-flight's plugin download **refuse** (fail closed). There are two exceptions,
each announced with a warning: a development build (version `dev` or `…-dev`), or a server on
this computer. Only then is the key the server publishes (`/api/creator/signing-key.pem`)
used. Whoever can write the download folder can never swap the key.

## Attribution and terms checklist (CRT-07)

Checked against Anthropic's public pages on 2026-11-29 (the sources ADR-009 lists). Re-check
before launch (A-8), and whenever Claude Code's terms or extension points change.

- [x] **Claude Code is not modified.** Creator `exec`s the official `claude` from Anthropic's
  channel and configures it only through supported extension points: `--plugin-dir`,
  `--settings`, documented user-settings keys and a plugin (skills, hooks, output styles). No
  wrapping of the TUI, no patching.
- [x] **No sign-in method is removed or restricted.** No managed settings, no
  `forceLoginMethod`, no `allowedProviders`; `/login` stays available. A unit test fails if
  the session settings ever set those keys.
- [x] **Attribution reads "runs Claude Code".** The banner, the status line and help text say
  it. Never "powered by Claude Code" (ADR-010), checked by tests. Note:
  `docs/brand/voice-and-copy.md` still shows "powered by Claude Code" in its examples and should
  follow ADR-010 (docs-brand zone, see the report).
- [x] **No Anthropic or Claude names or logos in our product name or logo.** The product is
  "Creator" / "FaithTech PathCreators". The plugin is named `faithtech`, which passes
  `claude plugin validate`'s reserved-name check.
- [x] **No implied endorsement.** No "official", "partner" or "certified" wording. Both output
  styles tell Claude to say plainly, if asked, that Creator is FaithTech's launcher and isn't made
  or endorsed by Anthropic.
- [x] **Claude Code's own header stays visible** (name and version). Creator's banner uses its
  own frame and doesn't imitate Claude Code's look or mascot.
- [x] **Plain `claude` keeps working** (CRT-08), so Creator is a recommendation, not a lock-in.
- [ ] **Commercial Terms and Usage Policy.** Owner decision ADR-010 (internal use). Builders
  should accept a PathCreators acceptable-use notice that includes Anthropic's Usage Policy
  (E05/E14, not built here).
- [ ] **Before launch:** the owner re-reads <https://code.claude.com/docs/en/legal-and-compliance>
  and <https://www.anthropic.com/legal/trademark-guidelines>. Optionally confirm by email that
  launcher plus plugin plus settings counts as "running Claude Code as published" (ADR-001,
  optional questions).

## Privacy: session metadata (CRT-09)

What Creator records about sessions, all on the builder's computer:

| Recorded | Where | Kept |
| --- | --- | --- |
| Session start: time, Creator version, plugin version, each pre-flight check's outcome (`ok` / `fixed` / `warn` / `fail`) | `<cache>/pathcreators/sessions.jsonl` | last 200 lines |
| Session stop: time, Claude Code's end reason (e.g. `prompt_input_exit`) | same file | same |
| Per-session hook counters: prompt count, when the last reminder was given (no prompt text) | `<cache>/pathcreators/hook-state.json` | 48 hours |
| The team status from the server | `<cache>/pathcreators/session.json` | replaced every minute |

What it never records: prompts, Claude's answers, code, file names, the working folder, or the
access key. The hooks read only `session_id`, `source` and `reason` from Claude Code's hook input
(`launch.HookInput`); the prompt field is not read. A unit test checks that check messages don't
reach the log, and the demo checks that the log's keys are only the ones above.

Nothing is sent to PathCreators. `creator help-me` (and `/help-me`) shows the last five entries
on screen, so the builder can choose to show them to whoever helps; the help request carries
only the doctor report. `creator uninstall` removes the
cache folder, and the plugin folder with Creator's own folder.

The server sees one status request a minute per computer while Creator runs. It is logged like
any API request (path, status, duration, no body) under the existing retention rules.

**For the privacy notice** (E14.S5 owns the page): "Creator keeps a short log on your computer of
when sessions started and stopped, its version and its setup checks, so we can help you if
something goes wrong. It never records your prompts or your code, and it only leaves your
computer if you share it with us."

## Commands at a glance

| Command | For |
| --- | --- |
| `creator` | start building (banner, pre-flight, Claude Code) |
| `creator update [--check]` | the latest Creator and the event's plugin |
| `creator session [--json]` | what `/team-status` shows |
| `creator deploy-status [--wait] [--json]` | the app's address and latest deploy; follow a push until live (E10.S4) |
| `creator help-me [--send]` | what `/help-me` does (it sends) |
| `creator statusline` (hidden) | Claude Code's status line |
| `creator hook session-start\|prompt\|session-end` (hidden) | the plugin's hooks |

## Demo and tests

- `backend/tests/db/test_creator_terminal_demo.py`: the story demo with the real API, gateway,
  `creator` and `claude` (print mode), in a sealed HOME against the fake upstream. It covers the
  banner and launch within 5 s in the team repo, the welcome hook, the status line command and its
  request limit, `/team-status`, plain `claude` through the gateway, and the session log. Run:
  `cd backend && uv run pytest tests/db/test_creator_terminal_demo.py -v -s`.
- `backend/tests/db/test_creator_session_api.py`: the endpoint, pins and channel.
- `backend/tests/db/test_creator_commands_demo.py` (E10.S4): `/inspire onboarding` through the
  design gateway and the fake Mobbin, applying a suggestion, "commit and push my changes"
  followed to live by `creator deploy-status` (a local bare repository as GitHub, a deploy runner
  reporting through the real callback with fake Actions OIDC tokens), the status line turning
  green with the address, then a failed deploy explained and shown red.
  `backend/tests/db/test_creator_deploys_api.py`, `backend/tests/unit/test_creator_commands.py`,
  `cli/internal/deploys`, `cli/cmd/deploy_status_test.go`,
  `cli/internal/launch/statusline_deploy_test.go`.
- Go: `cli/internal/launch` (cache, pre-flight, formatting, hooks, plugin install), `release`,
  `update`, `setup/steps/faithtech_plugin_test.go`, `doctor/checks/faithtech_plugin_test.go`,
  `cmd/launch_test.go`.

Run locally against the dev stack:

```sh
creator-plugin/package.sh                 # → .run/creator-plugin (signed with the dev key)
export PATHCREATORS_CREATOR_PLUGIN_DIR=$PWD/.run/creator-plugin
export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=$(openssl pkey -in .run/creator-release-key/signing-key.pem -pubout -outform DER | openssl base64 -A)
just up
creator login && creator setup && creator
```

## Going live

- **Plugin channel:** run `creator-plugin/package.sh <dir>` in the release pipeline with
  `CREATOR_SIGNING_KEY` / `CREATOR_SIGNING_KEY_PASSWORD_FILE`, which are the same secrets as the
  Creator release (`creator_signing_private_key`, `creator_signing_private_key_password`).
  Upload `<dir>` to the volume mounted as `PATHCREATORS_CREATOR_PLUGIN_DIR`. Set
  `PATHCREATORS_CREATOR_PLUGIN_VERSION`, and pin running events with
  `PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS`.
- **Built-in release key:** the release pipeline must run `cli/release/build-local.sh` with the
  production `CREATOR_SIGNING_KEY` (it builds the public half into creator), or set
  `CREATOR_SIGNING_PUBLIC_KEY` for GoReleaser. A release binary without it refuses updates and
  plugin downloads.
