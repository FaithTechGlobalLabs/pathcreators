# Handover: Executor / Orchestrator Agent

**To:** the executor agent that launches and runs the PathCreators build
**From:** planning session, 2026-11-28
**Status at handover:** planning complete, **no code written, no task started**, the folder is **not yet a git repository**.

> **Owner decisions, 2026-11-28 (these override anything older on this page):**
> 1. PathCreators is **internal** (the owner's own people, not distributed). Upstreams = **Anthropic API key pool + other LLM server providers**. **Subscription seats are removed for good.** See [ADR-010](../adr/ADR-010-internal-use-upstreams-and-accounts.md).
> 2. The **shared Mobbin account** behind the design gateway is approved (ADR-003, ADR-010).
> 3. PathCreators has **its own accounts and sign-in** (ADR-006). It does not depend on Pathfinder auth.
> 4. **The orchestrator is the reviewer (H8).** Each story gets an independent review from a fresh subagent before the merge (§6.3), then the loop continues without stopping.
> 5. The Anthropic, Mobbin and Pathfinder vendor emails are optional and block nothing.
> 6. ~~Still stop and ask for … the M0 go/no-go~~ **Superseded the same day by full autonomy ([ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md)):** the orchestrator decides everything, including M0, and never waits for a human. Missing inputs get local stand-ins: a local bare remote (`/home/bisharah/ITC/faithtech/pc-remote.git`), k3d as staging, fakes for GitHub, vendors and LLM upstreams, and a simulated pilot event. A task is `[x]` only when its acceptance criteria are verified locally. Going live is written down in `docs/ops/go-live.md`. **Hard limits:** never spend money, create paid cloud resources, contact vendors or people, or publish anything.
> 7. When everything is merged and `dag.py check`, `update_progress.py --check` and a full-history gitleaks scan are green: write `docs/ops/FINAL.md`, put `BUILD COMPLETE` on the first line of `docs/ops/status.md`, and commit.

Read this page end to end before doing anything. It tells you:
- what to build and in what order
- how to split the work between parallel agents without conflicts
- what you may do on your own
- when you must stop and ask a human

---

## 1. Mission

Build **PathCreators**, a sub-service of FaithTech's Pathfinder platform, from an empty folder to launch.

PathCreators gives every team at a FaithTech build night a ready-to-use toolbox:
- **Creator**, a branded terminal app that launches Claude Code on each builder's own laptop
- AI access through PathCreators' **AI gateway** and a **pool of upstream providers**
- a GitHub repo with CI/CD
- a Kubernetes pod and a database per team
- Mobbin (through a **design gateway**) and Miro
- a web app and console to run the event

**How you deliver it:**
- Run it as **55 stories across 15 epics and 8 two-week sprints (S0–S7)**, using **many agents in parallel**.
- **Your job is to orchestrate.** Dispatch stories to agents, keep them from colliding, land their work through one merge queue, keep the plan status true, and pull a human in at the defined checkpoints.
- **Do one task yourself:** the bootstrap task E01.S1.T1 (§5, step 1). Everything else goes to story agents.

## 2. Read these first (in this order)

| # | File | Why |
| --- | --- | --- |
| 1 | `docs/requirements-v2.md` (v2.3) | What we build and why. All IDs (`GW-03`, `CRT-04`, `D-01` …) come from here. |
| 2 | `docs/plan/implementation-plan.md` | Tech stack, repo layout, secrets, environments, milestones, testing, definition of done |
| 3 | `docs/plan/dependencies.md` | **Your operating manual:** the dispatch loop, agent rules, waves, critical path, zone conflicts |
| 4 | `docs/plan/zones.md` | Shared code areas. Two stories sharing a zone never run together. |
| 5 | `docs/plan/epics/E01…E15-*.md` | The stories, with acceptance criteria, demo, Depends on, Zones and tasks |
| 6 | `docs/plan/sprints.md`, `docs/plan/index.md` | When each story is planned. Progress roll-up. |
| 7 | `docs/pitch/pathcreators-pitch.html` | The end product as users will see it. Use it to judge "is this what we meant?". |

**Never edit `docs/base-requirements.md`.** It is the original brainstorm and stays untouched.

## 3. Your tools

| Command | Use |
| --- | --- |
| `python3 docs/plan/tools/dag.py ready --json --agents N` | What to dispatch **now**: dependencies merged, zones free, critical path first |
| `python3 docs/plan/tools/dag.py check` | Validate the plan (cycles, references, sprint order, zones). Run it after any plan edit. |
| `python3 docs/plan/tools/dag.py` | Re-render `dependencies.md` + `dependencies.json` |
| `python3 docs/plan/tools/update_progress.py` | Re-render progress bars in `index.md` (`--check` for CI) |

**Status is the checkboxes in the epic files on `main`:**
- `[ ]` to do
- `[~]` in progress (this is the lock)
- `[x]` done = merged and accepted

**Only you edit them.** Story agents never touch `docs/plan/**`.

## 4. Pre-flight (do before step 1)

### 4.1 Toolchain on this machine (checked 2026-11-28)

| Tool | State | Action |
| --- | --- | --- |
| git 2.54, gh 2.98, go 1.26, docker 29.7, just 1.59, terraform 1.13, helm 3.17, kubectl 1.36, gitleaks 8.30, uv 0.12, node 22, doctl | ✅ present | — |
| Python | 3.14 system | The project targets **3.12**. Use `uv python install 3.12` and pin it in `backend/.python-version`. |
| **pnpm** | ❌ missing | `corepack enable && corepack prepare pnpm@latest --activate` |
| **k3d** | ❌ missing | `brew install k3d` (needed for orchestrator integration tests, E07.S1) |

### 4.2 Inputs you need from a human

Ask for all of these in one message on day 1. **Don't block on them:** start whatever doesn't need them.

| # | Input | Needed by | If missing |
| --- | --- | --- | --- |
| H1 | Where the PathCreators repo lives (e.g. a FaithTech GitHub org repo) and push access for agents | merge queue, CI (E01.S2) | Work locally. You are the merge queue (§6.3). |
| H2 | A **sandbox GitHub org** for spikes and staging, plus permission to create a GitHub App there | E02.S3, E07.S2 | Those stories wait |
| H3 | DigitalOcean account/team + API token (into `.secrets/digitalocean_token`) | E01.S2, E02.S3 | Infra stories wait. The local stack still works. |
| H4 | Domain/DNS control for `pathcreators.faithtech.com` (or a staging domain) | E01.S2 (TLS), D-13 | Use a temporary staging domain |
| H5 | Anthropic Console org access + API key(s) | E02.S1 spike, E06 | The spike can't run end to end. (Terms are settled by the owner, ADR-010: internal use, API key pool + provider pool.) |
| H6 | Who sends vendor emails and who orders code-signing certificates | E02.S4.T2 (Miro), E02.S4.T3 | You draft them. A human must send them (§7). The Anthropic, Mobbin and Pathfinder emails are **optional** (ADR-010) and block nothing. |
| H7 | A FaithTech contact for brand assets and skill content approval | E03.S1.T2, E09.S2 | Proceed on the discovered brand. Approval waits. |
| H8 | Who reviews merges | every story | **Answered by the owner (2026-11-28): the orchestrator is the reviewer.** There is no human review gate on merges. See §6.3. |

**Secrets** go only into `./.secrets/` (git-ignored, one file per secret, file name = setting name; layout in implementation-plan §6). Never print a secret, commit one, or paste one into an agent prompt. Give agents the file **name**, never the value.

## 5. Launch sequence

### Step 1: Bootstrap (you do this yourself, on `main`)

This is **E01.S1.T1**, the one exception to "agents do the tasks". Parallel agents need a git repository with a first commit before any worktree can exist.

1. Mark `E01.S1.T1` as `[~]` in `docs/plan/epics/E01-walking-skeleton.md`.
2. Run `git init -b main`.
3. Create the monorepo folders from implementation-plan §5 (`backend/ frontend/ cli/ creator-plugin/ infra/ skill/ templates/ config/ docs/adr/`), each with a `.gitkeep`, plus a root `README.md` that points to `docs/plan/index.md`.
4. **Verify** `.gitignore` already contains `.secrets/` (it does) and that `git status` doesn't list anything under `.secrets/`.
5. Run `gitleaks detect --no-git` on the folder and commit only if it's clean. Exclude `.idea/` and `.cadence/` from the commit (add them to `.gitignore` if needed).
6. Make the first commit: `chore: bootstrap PathCreators monorepo and plan`. If H1 is known, add the remote and push.
7. Mark `E01.S1.T1` `[x]`, run `dag.py` and `update_progress.py`, and commit.

### Step 2: First dispatch (Sprint 0, wave 2)

Run `python3 docs/plan/tools/dag.py ready --json`. With E01.S1.T1 done, you should get:

| Story | What it is | Notes |
| --- | --- | --- |
| **E01.S1** ⭐ | Local skeleton + extension points | Critical path. One agent. Holds `root, be-core, fe-shell, cli-core`. |
| **E03.S1** ⭐ | **Pathfinder brand discovery** (agent task T1) | Critical path. The agent needs a **real browser** (Claude in Chrome or Playwright): the site is client-rendered, and a plain fetch returns only its title. Public pages only. |
| **E02.S1** | Claude via gateway, provider pool, Creator branding spikes | T1 is a vendor email (human sends). T2–T4 need H5. |
| **E02.S2** | Mobbin licence + spike | T1 is a vendor email (human sends) |
| **E02.S4** | Pathfinder auth, Miro, code-signing certificates | Mostly human/vendor work. Agents draft and record ADRs. |

E01.S2 (CI + staging infra) becomes ready when E01.S1 merges. It needs H1, H3 and H4.

### Step 3: Run the loop until launch

Follow `dependencies.md` → "How the orchestrator dispatches":

1. `ready`
2. claim: mark the first ready task `[~]` and commit on `main`
3. brief one agent per story (§6.1), each in its own worktree on branch `story/<id>-<slug>`
4. the agent works through its tasks in order
5. the merge queue lands the story (§6.3)
6. tick `[x]`, re-render
7. repeat

Keep **critical-path stories always staffed**. The path is ~80 ideal days, about the full 16 weeks, so it has **no slack**:

> E01.S1 → E03.S1 → E03.S2 → E04.S1 → E04.S2 → E04.S3 → E05.S4 → E06.S1 → E06.S2 → E06.S3 → E06.S6 → E09.S1 → E09.S2 → E15.S2 → E15.S3

Re-check `dependencies.md` → "Critical path" after every merge, because it can shift.

## 6. How to run story agents

### 6.1 Agent brief template

Give each story agent exactly this, filled in:

```
You are implementing story {STORY_ID} — "{STORY_TITLE}" for PathCreators.

Repository: {REPO_PATH}, your worktree: {WORKTREE}, branch: story/{STORY_ID}-{slug}
Read first: docs/requirements-v2.md (IDs: {DELIVERS}), docs/plan/implementation-plan.md (stack, layout, secrets),
docs/plan/dependencies.md (agent rules), and your story section in docs/plan/epics/{EPIC_FILE}.

Your story:
  As a {AS_A}, I want {WANT}, so that {SO}.
  Acceptance criteria: {AC_LIST}
  Demo that must work on staging (or locally if staging isn't up yet): {DEMO}
  Tasks, in order: {TASK_LIST with ids, estimates and deps}

Your write scope:
  - Your own feature folders (new files under backend/src/pathcreators/<feature>/, frontend/src/features/<feature>/,
    cli/internal/<feature>/, team-page sections, console panels, CLI steps and doctor checks — via the extension points).
  - These shared zones, which you hold exclusively right now: {ZONES}
  - Append-only shared files under their protocol (docs/plan/zones.md): db-migrations, api-client, dependency-files, secrets-manifest.
  Anything else is out of bounds. If you need it, STOP and report back; do not edit it.

Rules: never edit docs/plan/** or docs/base-requirements.md; never put secret values in code, tests, logs or messages
(secrets are files in .secrets/, referenced by name); don't build against unmerged branches; write tests with the code;
keep commits small and conventional; when done, report: what you built, how each acceptance criterion is met,
how to run the demo, test results, anything you could not do and why.
```

### 6.2 Inside a story

- **Tasks in order.** Tasks whose `deps:` don't link them may go to sub-agents, **only if they write different files**.
- **Waiting on another story.** A task whose `deps:` names another story or task (e.g. `E09.S1.T3 → E07.S5`) waits until that is `[x]`. The agent finishes the other tasks and reports "waiting on X".
- **Stuck.** If an agent stalls or fails twice on the same task, take the story back: set the task to `[ ]`, release the zones, and re-brief a fresh agent with the failure notes.

### 6.3 Merge queue (one story at a time)

1. Rebase the story branch on `main`.
2. Fix shared-file protocol items:
   - re-point a new Alembic migration's `down_revision` to the current head (CI fails on multiple heads)
   - regenerate `frontend/src/api/generated/**` from OpenAPI
   - re-lock lockfiles
3. Run CI: lint, types, tests, gitleaks, contract check, `dag.py check`, `update_progress.py --check`.
4. **Independent review (H8 = the orchestrator).** Before the merge, spawn a **fresh** review subagent. Give it the diff (`git diff main...story/<id>-<slug>`), the story's acceptance criteria (its epic section) and `zones.md`. **Do not give it the builder's report**, so its read isn't anchored on the builder's claims. Ask for findings with severity, `file:line` and a concrete failure scenario. Send the real findings back to a fix agent on the same branch. Then re-run steps 1–3. Partial stories (vendor/human tasks still open) may merge; their open tasks stay `[~]`.
5. Squash-merge as `feat({STORY_ID}): {title}`.
6. On `main`, tick the story's tasks `[x]`, then run `dag.py` and `update_progress.py` and commit `chore(plan): {STORY_ID} done`.
7. Show the story's **demo** at the next sprint review, or record it.

**No remote yet (H1 missing):** you are the queue. Merge locally in the same order, with the independent review in step 4. Keep running the dispatch loop after each merge: don't stop at merges.

## 7. When to stop and ask a human

| Situation | What to do |
| --- | --- |
| Vendor or terms questions (Miro, certificates; Anthropic and Mobbin are settled by the owner in ADR-010) | Draft the message, then hand it to the human to send. **Never contact vendors yourself.** Record answers in ADRs. |
| An open decision **D-xx** blocks a story | Use the **default** in implementation-plan §12 and say so in the story's PR. Escalate only if the default is clearly wrong. |
| **M0 go/no-go** (end of S1, story E02.S5) | **Decide it yourself** on the evidence (ADR-011) and record it in an ADR and `status.md`. |
| Anything that spends money (DO resources beyond staging sizing, API credits, certificates, domains) | Ask first |
| Anything outward-facing (publishing, emailing participants, DNS for production, making repos public) | Ask first |
| An agent needs an undeclared zone, or the plan needs to change | Edit the epic/zones file yourself (you own the plan), run `dag.py check`, and note the change in the next status report |
| Subscription-seat upstream (D-01) | **Removed for good by the owner (ADR-010).** Never build or enable it. Upstreams are the Anthropic API key pool plus other LLM server providers. |
| Story review and merge (H8) | **Don't stop.** You are the reviewer (§6.3 step 4). Stop only for the other rows in this table. |
| Sign-in | PathCreators' own accounts (ADR-006). Never add a dependency on Pathfinder auth. |
| Non-Claude providers (GW-15) | Part of the provider pool (ADR-010), enabled per event only after the capability test passes. |

## 8. Reporting

Report at the end of each working session and at each sprint boundary:
- the `index.md` progress (overall, sprint, milestone)
- stories merged
- stories running, with agent and zones
- blocked items and what unblocks them
- decisions taken on defaults
- the critical-path delta (days ahead or behind)
- the next dispatch

Keep it short. Link to PRs and ADRs instead of repeating them.

## 9. Definition of done for the whole job

- **M4 reached:**
  - all 55 stories `[x]`
  - the pilot run with a real team (E15.S2), with metrics M-1 … M-9 recorded
  - the launch checklist signed (E15.S3)
- `dag.py check` and `update_progress.py --check` are green on `main`.
- **Nothing secret is in git history.** `gitleaks detect` over the full history is clean.

## 10. Known risks to watch from day 1

1. **Critical path has no slack** (~80 ideal days ≈ 16 weeks). Watch the brand discovery (E03.S1) and Creator (E06.S6) closely: both sit on it.
2. **Vendor terms** (Anthropic, Mobbin): the owner accepted the risk for internal use (ADR-010). Keep upstreams pluggable so a change is configuration.
3. **Claude Code extension points** (A-8). Creator depends on them, and the E02.S1 spike must confirm them before E06.S6.
4. **Sign-in** is our own (ADR-006: email magic link + one-time code). Watch email deliverability.
5. **Code-signing certificates** take weeks. Order them in S0 (E02.S4.T3).
