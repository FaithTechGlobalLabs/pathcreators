# PathCreators — Delivery Plan & Progress

PathCreators is a sub-service of Pathfinder. It gives every team at a FaithTech build a ready-to-use toolbox: Claude Code tunnelled to their devices, a repo with CI/CD, a pod, a database, Mobbin and Miro.

| Document | What it is |
| --- | --- |
| [`../requirements-v2.md`](../requirements-v2.md) | Requirements (v2.2): what we build and why. IDs such as `GW-03` come from here. |
| [`implementation-plan.md`](./implementation-plan.md) | How we build it: tech stack, architecture, repo layout, secrets, environments, milestones, testing, definition of done |
| [`sprints.md`](./sprints.md) | Which **stories** land in which sprint (S0–S7, 2-week sprints) |
| [`epics/`](./epics/) | Epics → stories → tasks. **Task status lives here.** |
| [`handover-executor.md`](./handover-executor.md) | **Start here if you are the executor agent:** mission, pre-flight, launch sequence, agent brief template, merge queue, escalation rules |
| [`dependencies.md`](./dependencies.md) | **Dependency chart and parallel-work protocol** for the multi-agent orchestrator: waves, critical path, zone conflicts, `dag.py ready` |
| [`zones.md`](./zones.md) | The shared code areas (zones) that two agents must never write at the same time |
| [`../pitch/pathcreators-pitch.html`](../pitch/pathcreators-pitch.html) | Pitch deck: what the end product feels like (open in a browser) |

## How the plan is built

The plan is cut into **vertical slices**, not technical layers.

- **Epics** are user outcomes, ordered so PathCreators grows as one running story:
  1. a running skeleton
  2. a builder talking to Claude
  3. a team shipping its app
  4. running an event
  5. closing it cleanly
  6. hardening
  7. the pilot
- **Stories** are "As a … I want … so that …" slices. Each one has acceptance criteria and a **demo** that runs on staging at the sprint review.
- **Tasks** are the build steps of one story across backend, frontend, CLI and infra, listed in build order.

**The running story, epic by epic:**

| # | Epic | What works when it's done |
| --- | --- | --- |
| E01 | A running PathCreators skeleton | `just up` works locally; every merge is live on staging |
| E02 | Proven foundations | Vendor and architecture assumptions answered (M0) |
| E03 | Looks and sounds like Pathfinder | Branded, accessible shell from the **Pathfinder brand discovery** |
| E04 | Sign in, set up events, form teams | Pathfinder sign-in, events, teams, invites |
| E05 | Teams arrive prepared | Intake with GitHub usernames, summary, approval |
| E06 | Builders build with Claude on their own devices | One command → `creator` opens a branded Claude Code session through the AI gateway and its provider pool |
| E07 | Teams ship their app | Environment → Create repository → push → live app with DB (M1) |
| E08 | Brainstorm together | A Miro board per team |
| E09 | Guided by the FaithTech skill | Idea → deployed app, guided |
| E10 | Design inspiration & team context in Claude | Mobbin via the design gateway; Claude sees deploys and logs |
| E11 | One place to start and get help | Checklist, quick-start, Get help |
| E12 | Run the event from one screen | Overview, actions, alerts, admin (M2) |
| E13 | Close cleanly, within budget | Access ends, close policy, spend caps |
| E14 | Safe and reliable at event scale | Isolation, load, observability, signed installer (M3) |
| E15 | Pilot and launch | Real team end to end; launch (M4) |

**Stack at a glance:**

- **Backend and services:** FastAPI (Python 3.12), PostgreSQL, Redis, Procrastinate
- **Frontend:** React + Vite + TypeScript (Tailwind, shadcn/ui)
- **Creator terminal app:** Go, plus a Claude Code plugin
- **Hosting:** DigitalOcean Kubernetes, managed Postgres, GitHub Actions, Terraform + Helm
- **Secrets:** local secrets in git-ignored `./.secrets/`

**How to update progress:**

1. In the relevant `epics/Exx-*.md`, change a task's box to `[~]` (in progress) or `[x]` (done).
2. Run `python3 docs/plan/tools/update_progress.py`. It also warns if a story's `**Sprint:**` line and `sprints.md` disagree.
3. Commit the epic file and `index.md` together. `--check` can run in CI to catch a stale index.
4. **For parallel agents:** run `python3 docs/plan/tools/dag.py ready --json --agents N` to get what can be dispatched now without conflicts, and `dag.py` to re-render the chart ([`dependencies.md`](./dependencies.md)).

## Progress

<!-- progress:start -->
_Last regenerated: 2026-11-28 · effort-weighted (ideal days) · █ done · ▒ in progress · ░ to do_

### Overall

`▒▒░░░░░░░░░░░░░░░░░░` **5%** · 0/55 stories done · 1/163 tasks done, 19 in progress · 0.5/224.5 ideal days

### Milestones

| Milestone | By end of | Progress | % | Stories done |
| --- | --- | --- | ---: | ---: |
| **M0** | S1 | `▒▒▒▒▒▒▒░░░░░░░░░░░░░` | 18% | 0/12 |
| **M1** | S4 | `▒▒▒░░░░░░░░░░░░░░░░░` | 7% | 0/31 |
| **M2** | S5 | `▒▒░░░░░░░░░░░░░░░░░░` | 6% | 0/40 |
| **M3** | S6 | `▒▒░░░░░░░░░░░░░░░░░░` | 5% | 0/52 |
| **M4** | S7 | `▒▒░░░░░░░░░░░░░░░░░░` | 5% | 0/55 |

### Sprints

| Sprint | Goal | Progress | % | Stories | Effort (d) | Status |
| --- | --- | --- | ---: | ---: | ---: | --- |
| [S0](./sprints.md#s0--skeleton-running-brand-captured-vendor-questions-out) | Skeleton running, brand captured, vendor questions out | `▒▒▒▒▒▒▒▒▒▒▒▒▒░░░░░░░` | 32% | 0/6 | 32.5 | 🔄 In progress |
| [S1](./sprints.md#s1--proven-foundations-sign-in-events-and-teams) | Proven foundations; sign in, events and teams · **M0** | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | 27.5 | ⏳ Not started |
| [S2](./sprints.md#s2--teams-arrive-prepared-a-builder-talks-to-claude) | Teams arrive prepared; a builder talks to Claude | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | 26.5 | ⏳ Not started |
| [S3](./sprints.md#s3--fair-share-event-windows-and-creator-environments-appear-automatically) | Fair share, event windows and Creator; environments appear automatically | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/5 | 32 | ⏳ Not started |
| [S4](./sprints.md#s4--teams-ship-their-app-provider-pool-boards-the-skill-guides-them) | Teams ship their app; provider pool; boards; the skill guides them · **M1** | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/8 | 39 | ⏳ Not started |
| [S5](./sprints.md#s5--event-path-design-gateway-team-page-console-close-and-budget) | Event path: design gateway, team page, console, close and budget · **M2** | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/9 | 29.5 | ⏳ Not started |
| [S6](./sprints.md#s6--safe-at-scale-skill-approved-runbook-ready) | Safe at scale, skill approved, runbook ready · **M3** | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/12 | 29 | ⏳ Not started |
| [S7](./sprints.md#s7--pilot-and-launch) | Pilot and launch · **M4** | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | 8.5 | ⏳ Not started |

### Epics

| Epic | Progress | % | Stories | Effort (d) | Status |
| --- | --- | --- | ---: | ---: | --- |
| [E01 — A running PathCreators skeleton](./epics/E01-walking-skeleton.md) | `█▒▒▒▒▒▒▒░░░░░░░░░░░░` | 22% | 0/2 | 19.5 | 🔄 In progress |
| [E02 — Proven foundations (validation)](./epics/E02-proven-foundations.md) | `▒▒▒▒▒▒▒▒▒▒▒▒▒▒░░░░░░` | 34% | 0/5 | 15.5 | 🔄 In progress |
| [E03 — Looks and sounds like Pathfinder](./epics/E03-pathfinder-look-and-feel.md) | `▒▒▒▒▒░░░░░░░░░░░░░░░` | 12% | 0/2 | 8 | 🔄 In progress |
| [E04 — Sign in, set up events, form teams](./epics/E04-events-and-teams.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | 17 | ⏳ Not started |
| [E05 — Teams arrive prepared](./epics/E05-teams-arrive-prepared.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | 10 | ⏳ Not started |
| [E06 — Builders build with Claude on their own devices](./epics/E06-build-with-claude.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/7 | 48 | ⏳ Not started |
| [E07 — Teams ship their app](./epics/E07-teams-ship-their-app.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | 30 | ⏳ Not started |
| [E08 — Brainstorm together (Miro)](./epics/E08-brainstorm-together.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | 2.5 | ⏳ Not started |
| [E09 — Guided from idea to deployed app (FaithTech skill)](./epics/E09-guided-by-the-skill.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | 9 | ⏳ Not started |
| [E10 — Design inspiration & team context in Claude](./epics/E10-design-and-context-in-claude.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | 15.5 | ⏳ Not started |
| [E11 — One place to start and get help](./epics/E11-one-place-to-start.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | 7 | ⏳ Not started |
| [E12 — Run the event from one screen](./epics/E12-run-the-event.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | 11 | ⏳ Not started |
| [E13 — Close the event cleanly, within budget](./epics/E13-close-cleanly-within-budget.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | 8 | ⏳ Not started |
| [E14 — Safe and reliable at event scale](./epics/E14-safe-at-event-scale.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | 15 | ⏳ Not started |
| [E15 — Pilot and launch](./epics/E15-pilot-and-launch.md) | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | 8.5 | ⏳ Not started |

### Stories

<details><summary>All stories, in delivery order (click to expand)</summary>

| Story | Sprint | Progress | % | Tasks | Status |
| --- | --- | --- | ---: | ---: | --- |
| [E01.S1 — A developer runs PathCreators locally with one command](./epics/E01-walking-skeleton.md) | S0 | `█▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒` | 53% | 1/9 | 🔄 In progress |
| [E01.S2 — Every merged change is checked and live on staging](./epics/E01-walking-skeleton.md) | S0 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/8 | ⏳ Not started |
| [E02.S1 — We know builders can use Claude through our gateway](./epics/E02-proven-foundations.md) | S0 | `▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒` | 50% | 0/4 | 🔄 In progress |
| [E02.S2 — We know Mobbin can be shared from one organisation account](./epics/E02-proven-foundations.md) | S0 | `▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒` | 50% | 0/2 | 🔄 In progress |
| [E02.S4 — We know how users sign in, brainstorm, and trust the installer](./epics/E02-proven-foundations.md) | S0 | `▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒` | 50% | 0/3 | 🔄 In progress |
| [E03.S1 — We know Pathfinder's brand](./epics/E03-pathfinder-look-and-feel.md) | S0 | `▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒░░░░` | 40% | 0/3 | 🔄 In progress |
| [E02.S3 — We know a team can get a repo and a live app](./epics/E02-proven-foundations.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E02.S5 — Go / no-go on the architecture (M0)](./epics/E02-proven-foundations.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E03.S2 — A participant sees a branded, accessible PathCreators shell](./epics/E03-pathfinder-look-and-feel.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E04.S1 — I sign in with my PathCreators account](./epics/E04-events-and-teams.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E04.S2 — An event manager sets up an event](./epics/E04-events-and-teams.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E04.S3 — A leader forms a team and invites members](./epics/E04-events-and-teams.md) | S1 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E05.S1 — I complete my intake](./epics/E05-teams-arrive-prepared.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E05.S2 — I give my GitHub username](./epics/E05-teams-arrive-prepared.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E05.S3 — The event manager knows who is coming](./epics/E05-teams-arrive-prepared.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E05.S4 — The event manager approves teams](./epics/E05-teams-arrive-prepared.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E06.S1 — A builder signs in from the terminal](./epics/E06-build-with-claude.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E06.S2 — Claude Code works through PathCreators](./epics/E06-build-with-claude.md) | S2 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/5 | ⏳ Not started |
| [E06.S3 — Each team uses its fair share](./epics/E06-build-with-claude.md) | S3 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/5 | ⏳ Not started |
| [E06.S4 — Access follows the event window](./epics/E06-build-with-claude.md) | S3 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E06.S5 — My setup is safe, repeatable and reversible](./epics/E06-build-with-claude.md) | S3 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E06.S6 — Builders work in Creator, the branded terminal](./epics/E06-build-with-claude.md) | S3 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | ⏳ Not started |
| [E07.S1 — An approved team gets its environment automatically](./epics/E07-teams-ship-their-app.md) | S3 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | ⏳ Not started |
| [E06.S7 — Each request goes to the best available provider](./epics/E06-build-with-claude.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | ⏳ Not started |
| [E07.S2 — The leader creates the repository and everyone is invited](./epics/E07-teams-ship-their-app.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/6 | ⏳ Not started |
| [E07.S3 — I get the team repo on my laptop](./epics/E07-teams-ship-their-app.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E07.S4 — A push puts our app live](./epics/E07-teams-ship-their-app.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E07.S5 — Our app uses its own database](./epics/E07-teams-ship-their-app.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E07.S6 — Repo access follows team membership](./epics/E07-teams-ship-their-app.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E08.S1 — Each team has its own board](./epics/E08-brainstorm-together.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E09.S1 — A new builder is guided by the FaithTech skill](./epics/E09-guided-by-the-skill.md) | S4 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/4 | ⏳ Not started |
| [E10.S1 — I ask Claude for design inspiration](./epics/E10-design-and-context-in-claude.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/5 | ⏳ Not started |
| [E10.S2 — Claude knows my team's environment](./epics/E10-design-and-context-in-claude.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E10.S4 — Creator commands for inspiration and shipping](./epics/E10-design-and-context-in-claude.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E11.S1 — My team page tells me what to do next](./epics/E11-one-place-to-start.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E11.S2 — I can get help when I'm stuck](./epics/E11-one-place-to-start.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E12.S1 — I see every team's readiness and usage](./epics/E12-run-the-event.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E12.S2 — I can act on any team](./epics/E12-run-the-event.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E13.S1 — Access ends when the event ends](./epics/E13-close-cleanly-within-budget.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E13.S3 — No team exceeds its budget](./epics/E13-close-cleanly-within-budget.md) | S5 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E09.S2 — The skill is proven and approved](./epics/E09-guided-by-the-skill.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E11.S3 — Everyone can use it](./epics/E11-one-place-to-start.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E12.S3 — Problems reach me before teams notice](./epics/E12-run-the-event.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E12.S4 — Admins manage providers, models, prices and credentials](./epics/E12-run-the-event.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E13.S2 — Team work is kept or retired per policy](./epics/E13-close-cleanly-within-budget.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E14.S1 — Teams can't reach each other](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E14.S2 — The gateway stays fast under event load](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E14.S3 — We see problems before teams do](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E14.S4 — Creator is trusted on every supported OS](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E14.S5 — Personal data is handled responsibly](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E14.S6 — Pre-pilot adversarial review](./epics/E14-safe-at-event-scale.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E15.S1 — Event staff can run an event from the runbook](./epics/E15-pilot-and-launch.md) | S6 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/2 | ⏳ Not started |
| [E10.S3 — Participants browse inspiration on the team page (Should)](./epics/E10-design-and-context-in-claude.md) | S7 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |
| [E15.S2 — A real team completes the full journey](./epics/E15-pilot-and-launch.md) | S7 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/3 | ⏳ Not started |
| [E15.S3 — We launch](./epics/E15-pilot-and-launch.md) | S7 | `░░░░░░░░░░░░░░░░░░░░` | 0% | 0/1 | ⏳ Not started |

</details>

### In progress now

- **E01.S1.T2** Secrets convention: `.gitignore` check, `config/secrets.manifest.yaml`, `just check-secrets`, gitleaks pre-commit hook _(story E01.S1)_
- **E01.S1.T3** Backend scaffold: uv, FastAPI app factory, pydantic-settings with `secrets_dir=.secrets`, `/healthz`, structlog + request IDs, ruff/mypy/pytest _(story E01.S1)_
- **E01.S1.T4** Database layer: async SQLAlchemy 2, Alembic, base model (UUID PKs, timestamps), first migration, testcontainers fixtures _(story E01.S1)_
- **E01.S1.T5** Frontend scaffold: Vite + React + TS (pnpm), ESLint/Prettier, Vitest, Tailwind, React Router, TanStack Query; a health page calling the API _(story E01.S1)_
- **E01.S1.T6** Creator CLI scaffold: Go module, cobra, `creator version`, GoReleaser config, cross-compile for macOS/Windows/Linux _(story E01.S1)_
- **E01.S1.T7** Local stack: docker-compose (Postgres, Redis, Mailpit), justfile (`up`, `test`, `lint`, `check-secrets`), k3d helper script _(story E01.S1)_
- **E01.S1.T8** Engineering conventions: branching, commit style, PR template, review rules, ADR template, parallel-work protocol (dependencies.md) _(story E01.S1)_
- **E01.S1.T9** Extension points for parallel work: auto-discovered API routers, `import.meta.glob` frontend routes, team-page section and console panel registries, CLI command / setup-step / doctor-check registries, per-module settings classes, migration-head CI check _(story E01.S1)_
- **E02.S1.T1** Upstream terms: decided by the owner (ADR-010). Set up the Anthropic Console org + PathCreators workspace + spend limit (human, H5); optionally ask Anthropic about non-profit/event credits → ADR-001 _(story E02.S1)_
- **E02.S1.T2** Spike gateway + Claude Code: streaming, tool use, long sessions, error display; compare with LiteLLM → ADR-002 _(story E02.S1)_
- **E02.S1.T3** Provider pool spike: Anthropic API key pool, cloud-provider Claude, one non-Claude provider via translation; scripted Claude Code build task per provider; failover → ADR-008 _(story E02.S1)_
- **E02.S1.T4** Creator branding spike: a wrapper launches Claude Code with a plugin (skill, command, status line, output style, session hook); terms/attribution check → ADR-009 _(story E02.S1)_
- **E02.S2.T1** Mobbin terms: record the owner decision in ADR-003; API/MCP availability, limits and caching from Mobbin's docs (the email is optional) → ADR-003 _(story E02.S2)_
- **E02.S2.T2** Spike: call Mobbin with the org account from a minimal server-side MCP tool _(story E02.S2)_
- **E02.S4.T1** Choose PathCreators' own sign-in mechanism (accounts, email magic link / one-time code, identity-provider interface, account linking later) → ADR-006 _(story E02.S4)_
- **E02.S4.T2** Miro: board-per-team via API from a template, editing without accounts, plan/cost → ADR-007 _(story E02.S4)_
- **E02.S4.T3** Order the Apple Developer (notarisation) and Windows code-signing certificates _(story E02.S4)_
- **E03.S1.T1** Pathfinder branding guides discovery (agent task): an agent fetches pathfinder.faithtech.com (and faithtech.com) and collects the branding guidelines _(story E03.S1)_
- **E03.S1.T3** Voice & copy guide for new builders (plain language, purpose framing, error-message patterns) for web and CLI _(story E03.S1)_

<!-- progress:end -->

## Milestones

| | Exit criteria (summary — full text in [implementation-plan §8](./implementation-plan.md#8-delivery-phases-and-milestones)) |
| --- | --- |
| **M0 — Validated** (end S1) | Vendor assumptions settled in ADRs (E02). Users can sign in and form teams. |
| **M1 — Single-team path** (end S4) | One team goes end to end: intake → Claude through the gateway → repo → push → live app with DB, guided by the skill. |
| **M2 — Event path** (end S5) | Many teams in parallel. Design gateway, team page, console, close and budget guards. |
| **M3 — Pilot-ready** (end S6) | Isolation, load and observability done. Signed installer. Skill approved. Runbook rehearsed. |
| **M4 — Launch** (end S7) | Pilot done, fixes shipped, launch signed off. |

## First things to do (Sprint 0)

- **E01.S1, E01.S2:** the skeleton running locally and on staging.
- **E03.S1.T1:** the **Pathfinder branding guides discovery** agent task, which feeds the whole design system.
- **E02.S1, E02.S2, E02.S4:** send the vendor questions on day 1, because answers take time:
  - Anthropic terms and credits
  - Mobbin licence
  - Pathfinder auth
  - Miro
  - code-signing certificates
