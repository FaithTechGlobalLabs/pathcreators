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
_Last regenerated: 2026-12-02 · effort-weighted (ideal days) · █ done · ▒ in progress · ░ to do_

### Overall

`████████████████████` **100%** · 55/55 stories done · 163/163 tasks done, 0 in progress · 224.5/224.5 ideal days

### Milestones

| Milestone | By end of | Progress | % | Stories done |
| --- | --- | --- | ---: | ---: |
| **M0** | S1 | `████████████████████` | 100% | 12/12 |
| **M1** | S4 | `████████████████████` | 100% | 31/31 |
| **M2** | S5 | `████████████████████` | 100% | 40/40 |
| **M3** | S6 | `████████████████████` | 100% | 52/52 |
| **M4** | S7 | `████████████████████` | 100% | 55/55 |

### Sprints

| Sprint | Goal | Progress | % | Stories | Effort (d) | Status |
| --- | --- | --- | ---: | ---: | ---: | --- |
| [S0](./sprints.md#s0--skeleton-running-brand-captured-vendor-questions-out) | Skeleton running, brand captured, vendor questions out | `████████████████████` | 100% | 6/6 | 32.5 | ✅ Done |
| [S1](./sprints.md#s1--proven-foundations-sign-in-events-and-teams) | Proven foundations; sign in, events and teams · **M0** | `████████████████████` | 100% | 6/6 | 27.5 | ✅ Done |
| [S2](./sprints.md#s2--teams-arrive-prepared-a-builder-talks-to-claude) | Teams arrive prepared; a builder talks to Claude | `████████████████████` | 100% | 6/6 | 26.5 | ✅ Done |
| [S3](./sprints.md#s3--fair-share-event-windows-and-creator-environments-appear-automatically) | Fair share, event windows and Creator; environments appear automatically | `████████████████████` | 100% | 5/5 | 32 | ✅ Done |
| [S4](./sprints.md#s4--teams-ship-their-app-provider-pool-boards-the-skill-guides-them) | Teams ship their app; provider pool; boards; the skill guides them · **M1** | `████████████████████` | 100% | 8/8 | 39 | ✅ Done |
| [S5](./sprints.md#s5--event-path-design-gateway-team-page-console-close-and-budget) | Event path: design gateway, team page, console, close and budget · **M2** | `████████████████████` | 100% | 9/9 | 29.5 | ✅ Done |
| [S6](./sprints.md#s6--safe-at-scale-skill-approved-runbook-ready) | Safe at scale, skill approved, runbook ready · **M3** | `████████████████████` | 100% | 12/12 | 29 | ✅ Done |
| [S7](./sprints.md#s7--pilot-and-launch) | Pilot and launch · **M4** | `████████████████████` | 100% | 3/3 | 8.5 | ✅ Done |

### Epics

| Epic | Progress | % | Stories | Effort (d) | Status |
| --- | --- | --- | ---: | ---: | --- |
| [E01 — A running PathCreators skeleton](./epics/E01-walking-skeleton.md) | `████████████████████` | 100% | 2/2 | 19.5 | ✅ Done |
| [E02 — Proven foundations (validation)](./epics/E02-proven-foundations.md) | `████████████████████` | 100% | 5/5 | 15.5 | ✅ Done |
| [E03 — Looks and sounds like Pathfinder](./epics/E03-pathfinder-look-and-feel.md) | `████████████████████` | 100% | 2/2 | 8 | ✅ Done |
| [E04 — Sign in, set up events, form teams](./epics/E04-events-and-teams.md) | `████████████████████` | 100% | 3/3 | 17 | ✅ Done |
| [E05 — Teams arrive prepared](./epics/E05-teams-arrive-prepared.md) | `████████████████████` | 100% | 4/4 | 10 | ✅ Done |
| [E06 — Builders build with Claude on their own devices](./epics/E06-build-with-claude.md) | `████████████████████` | 100% | 7/7 | 48 | ✅ Done |
| [E07 — Teams ship their app](./epics/E07-teams-ship-their-app.md) | `████████████████████` | 100% | 6/6 | 30 | ✅ Done |
| [E08 — Brainstorm together (Miro)](./epics/E08-brainstorm-together.md) | `████████████████████` | 100% | 1/1 | 2.5 | ✅ Done |
| [E09 — Guided from idea to deployed app (FaithTech skill)](./epics/E09-guided-by-the-skill.md) | `████████████████████` | 100% | 2/2 | 9 | ✅ Done |
| [E10 — Design inspiration & team context in Claude](./epics/E10-design-and-context-in-claude.md) | `████████████████████` | 100% | 4/4 | 15.5 | ✅ Done |
| [E11 — One place to start and get help](./epics/E11-one-place-to-start.md) | `████████████████████` | 100% | 3/3 | 7 | ✅ Done |
| [E12 — Run the event from one screen](./epics/E12-run-the-event.md) | `████████████████████` | 100% | 4/4 | 11 | ✅ Done |
| [E13 — Close the event cleanly, within budget](./epics/E13-close-cleanly-within-budget.md) | `████████████████████` | 100% | 3/3 | 8 | ✅ Done |
| [E14 — Safe and reliable at event scale](./epics/E14-safe-at-event-scale.md) | `████████████████████` | 100% | 6/6 | 15 | ✅ Done |
| [E15 — Pilot and launch](./epics/E15-pilot-and-launch.md) | `████████████████████` | 100% | 3/3 | 8.5 | ✅ Done |

### Stories

<details><summary>All stories, in delivery order (click to expand)</summary>

| Story | Sprint | Progress | % | Tasks | Status |
| --- | --- | --- | ---: | ---: | --- |
| [E01.S1 — A developer runs PathCreators locally with one command](./epics/E01-walking-skeleton.md) | S0 | `████████████████████` | 100% | 9/9 | ✅ Done |
| [E01.S2 — Every merged change is checked and live on staging](./epics/E01-walking-skeleton.md) | S0 | `████████████████████` | 100% | 8/8 | ✅ Done |
| [E02.S1 — We know builders can use Claude through our gateway](./epics/E02-proven-foundations.md) | S0 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E02.S2 — We know Mobbin can be shared from one organisation account](./epics/E02-proven-foundations.md) | S0 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E02.S4 — We know how users sign in, brainstorm, and trust the installer](./epics/E02-proven-foundations.md) | S0 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E03.S1 — We know Pathfinder's brand](./epics/E03-pathfinder-look-and-feel.md) | S0 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E02.S3 — We know a team can get a repo and a live app](./epics/E02-proven-foundations.md) | S1 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E02.S5 — Go / no-go on the architecture (M0)](./epics/E02-proven-foundations.md) | S1 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E03.S2 — A participant sees a branded, accessible PathCreators shell](./epics/E03-pathfinder-look-and-feel.md) | S1 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E04.S1 — I sign in with my PathCreators account](./epics/E04-events-and-teams.md) | S1 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E04.S2 — An event manager sets up an event](./epics/E04-events-and-teams.md) | S1 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E04.S3 — A leader forms a team and invites members](./epics/E04-events-and-teams.md) | S1 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E05.S1 — I complete my intake](./epics/E05-teams-arrive-prepared.md) | S2 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E05.S2 — I give my GitHub username](./epics/E05-teams-arrive-prepared.md) | S2 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E05.S3 — The event manager knows who is coming](./epics/E05-teams-arrive-prepared.md) | S2 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E05.S4 — The event manager approves teams](./epics/E05-teams-arrive-prepared.md) | S2 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E06.S1 — A builder signs in from the terminal](./epics/E06-build-with-claude.md) | S2 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E06.S2 — Claude Code works through PathCreators](./epics/E06-build-with-claude.md) | S2 | `████████████████████` | 100% | 5/5 | ✅ Done |
| [E06.S3 — Each team uses its fair share](./epics/E06-build-with-claude.md) | S3 | `████████████████████` | 100% | 5/5 | ✅ Done |
| [E06.S4 — Access follows the event window](./epics/E06-build-with-claude.md) | S3 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E06.S5 — My setup is safe, repeatable and reversible](./epics/E06-build-with-claude.md) | S3 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E06.S6 — Builders work in Creator, the branded terminal](./epics/E06-build-with-claude.md) | S3 | `████████████████████` | 100% | 6/6 | ✅ Done |
| [E07.S1 — An approved team gets its environment automatically](./epics/E07-teams-ship-their-app.md) | S3 | `████████████████████` | 100% | 6/6 | ✅ Done |
| [E06.S7 — Each request goes to the best available provider](./epics/E06-build-with-claude.md) | S4 | `████████████████████` | 100% | 6/6 | ✅ Done |
| [E07.S2 — The leader creates the repository and everyone is invited](./epics/E07-teams-ship-their-app.md) | S4 | `████████████████████` | 100% | 6/6 | ✅ Done |
| [E07.S3 — I get the team repo on my laptop](./epics/E07-teams-ship-their-app.md) | S4 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E07.S4 — A push puts our app live](./epics/E07-teams-ship-their-app.md) | S4 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E07.S5 — Our app uses its own database](./epics/E07-teams-ship-their-app.md) | S4 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E07.S6 — Repo access follows team membership](./epics/E07-teams-ship-their-app.md) | S4 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E08.S1 — Each team has its own board](./epics/E08-brainstorm-together.md) | S4 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E09.S1 — A new builder is guided by the FaithTech skill](./epics/E09-guided-by-the-skill.md) | S4 | `████████████████████` | 100% | 4/4 | ✅ Done |
| [E10.S1 — I ask Claude for design inspiration](./epics/E10-design-and-context-in-claude.md) | S5 | `████████████████████` | 100% | 5/5 | ✅ Done |
| [E10.S2 — Claude knows my team's environment](./epics/E10-design-and-context-in-claude.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E10.S4 — Creator commands for inspiration and shipping](./epics/E10-design-and-context-in-claude.md) | S5 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E11.S1 — My team page tells me what to do next](./epics/E11-one-place-to-start.md) | S5 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E11.S2 — I can get help when I'm stuck](./epics/E11-one-place-to-start.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E12.S1 — I see every team's readiness and usage](./epics/E12-run-the-event.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E12.S2 — I can act on any team](./epics/E12-run-the-event.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E13.S1 — Access ends when the event ends](./epics/E13-close-cleanly-within-budget.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E13.S3 — No team exceeds its budget](./epics/E13-close-cleanly-within-budget.md) | S5 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E09.S2 — The skill is proven and approved](./epics/E09-guided-by-the-skill.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E11.S3 — Everyone can use it](./epics/E11-one-place-to-start.md) | S6 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E12.S3 — Problems reach me before teams notice](./epics/E12-run-the-event.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E12.S4 — Admins manage providers, models, prices and credentials](./epics/E12-run-the-event.md) | S6 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E13.S2 — Team work is kept or retired per policy](./epics/E13-close-cleanly-within-budget.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E14.S1 — Teams can't reach each other](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E14.S2 — The gateway stays fast under event load](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E14.S3 — We see problems before teams do](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E14.S4 — Creator is trusted on every supported OS](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E14.S5 — Personal data is handled responsibly](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E14.S6 — Pre-pilot adversarial review](./epics/E14-safe-at-event-scale.md) | S6 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E15.S1 — Event staff can run an event from the runbook](./epics/E15-pilot-and-launch.md) | S6 | `████████████████████` | 100% | 2/2 | ✅ Done |
| [E10.S3 — Participants browse inspiration on the team page (Should)](./epics/E10-design-and-context-in-claude.md) | S7 | `████████████████████` | 100% | 1/1 | ✅ Done |
| [E15.S2 — A real team completes the full journey](./epics/E15-pilot-and-launch.md) | S7 | `████████████████████` | 100% | 3/3 | ✅ Done |
| [E15.S3 — We launch](./epics/E15-pilot-and-launch.md) | S7 | `████████████████████` | 100% | 1/1 | ✅ Done |

</details>

### In progress now

_Nothing in progress._

<!-- progress:end -->

## Beyond the plan (extra work)

Work done on top of the 55 planned stories: hardening that came out of the reviews, the move to real infrastructure, and the public build story. Kept here by hand (outside the generated progress block), updated as each item merges.

`████████████████████` **13 of 13 done**

| # | Work | Why | Status | Where |
| --- | --- | --- | --- | --- |
| X-1 | Build moved to a new machine; dev stack and every test suite made to run on macOS | The first build machine ran out of usage; finishing needed a second one. Also closed a hole where the team repos' secret scan scanned nothing on Docker Desktop | ✅ Done | `8432174` |
| X-2 | Security batch 1: scoped pod secrets, per-team `count_tokens` limit, trusted Creator hosts, teams-database lock without a race, instant token revocation on every replica, total-outage alerts (F-01, F-02, F-04, F-05, F-08, F-15; R-01…R-04) | Threat-model findings (E14.S1) and the pre-pilot review (E14.S6) | ✅ Done | `eab6808` |
| X-3 | Security batch 2: deploy credential rotation on leave, safe repo adoption, restricted pod security and RoleBinding pins, no projected service-account tokens (F-03 partly, F-06, F-07, F-09; R-08, R-09) | Same reviews | ✅ Done | `d0fd469` |
| X-4 | Real staging on DigitalOcean at `staging.pathcreators.estephanbe.com`: delegated DNS zone, Let's Encrypt certificates (DNS-01), one Gateway per event merged on one load balancer, team egress blocked from platform databases with a drift guard, Terraform state kept outside the repo | Prove the platform on real cloud infrastructure, not only local stand-ins | ✅ Done, live | `6f50272` · [runbook](../engineering/staging-on-digitalocean.md) |
| X-5 | Final `main` deployed to staging; 19/19 smoke checks; owner seeded as admin | Keep staging equal to `main` | ✅ Done | image `9ee1745388ea` |
| X-6 | Public build-story page: code, tests and plan-vs-calendar numbers counted from the repo, and credits for the FaithTech hackathon team and framework | Open-source launch: show how it was built | ✅ Done | `e270a4d`, `9ee1745` |
| X-7 | Build-story page v2: renamed to `/how-this-was-built`, scroll-linked (Apple-style) motion, link from the home page | Owner request | ✅ Done | `504a154` |
| X-8 | Invite links and email + password accounts: organisers hand testers a single-use link that opens "Set up your account"; password sign-in next to the magic link; admin reset links | Testers must get in without an email provider | ✅ Done | `afa5a6c` |
| X-9 | Staging redeploy with page v2 and invite links; first tester links issued | Let testers in | ✅ Done | image `5f1c1bbae384` |
| X-10 | UI/UX modernisation: screenshot audit of every screen, prioritised recommendations, then implementation (design foundations first, then each area) | Owner: the UI/UX isn't standard or modern | ✅ Done, on staging | `ac2a7b5`…`0bf3787` |
| X-11 | User guide per role, with screenshots: tutorials, how-to guides, reference and explanation pages (Diátaxis + minimalism + Google/Microsoft style) | Owner: a full guide before deploying the redesign | ✅ Done | `7a9a892` (`just guide`) |
| X-12 | Guide inside the app at `/guide` (role-aware Help guide link, full-size screenshot viewer with captions and next/previous), home shows only live and upcoming events, redesign + guide deployed to staging (21/21 smoke checks) | Owner: couldn't find the guide; images too small in the viewer | ✅ Done, on staging | `fc05ad4` |
| X-13 | Published: PolyForm Noncommercial licence, a designed README (theme-aware screenshots, features by role, build stats), one author identity across the history, public repos on GitHub (estephanbe/pathcreators and FaithTechGlobalLabs/pathcreators) | Owner: share it with FaithTech and the community, no reselling | ✅ Done | `72ba553` |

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
