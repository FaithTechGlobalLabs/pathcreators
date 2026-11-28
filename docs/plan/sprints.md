# Sprints

Two-week sprints. **Stories** are scheduled into sprints. Every story is a running, demoable slice, so each sprint review shows working software on staging.
Task status lives in the epic files. To move a story, move its line to another sprint, change its `**Sprint:**` line in the epic file, and re-run `python3 docs/plan/tools/update_progress.py` (it flags mismatches).

Capacity assumption: ~28 ideal days per sprint (implementation-plan §9).

## S0 — Skeleton running, brand captured, vendor questions out

**Planned effort:** 32.5 ideal days · 6 stories · 29 tasks

**Sprint demo:** E01.S1; E01.S2; E02.S1; E02.S2; E02.S4; E03.S1

- E01.S1 — A developer runs PathCreators locally with one command (8d)
- E01.S2 — Every merged change is checked and live on staging (11.5d)
- E02.S1 — We know builders can use Claude through our gateway (6.5d)
- E02.S2 — We know Mobbin can be shared from one organisation account (1.5d)
- E02.S4 — We know how users sign in, brainstorm, and trust the installer (2.5d)
- E03.S1 — We know Pathfinder's brand (2.5d)

## S1 — Proven foundations; sign in, events and teams

**Milestone:** M0 (implementation-plan §8)

**Planned effort:** 27 ideal days · 6 stories · 18 tasks

**Sprint demo:** E02.S3; E02.S5; E03.S2; E04.S1; E04.S2; E04.S3

- E02.S3 — We know a team can get a repo and a live app (4.5d)
- E02.S5 — Go / no-go on the architecture (M0) (0.5d)
- E03.S2 — A participant sees a branded, accessible PathCreators shell (5.5d)
- E04.S1 — I sign in with my Pathfinder account (4d)
- E04.S2 — An event manager sets up an event (5d)
- E04.S3 — A leader forms a team and invites members (7.5d)

## S2 — Teams arrive prepared; a builder talks to Claude

**Planned effort:** 26.5 ideal days · 6 stories · 19 tasks

**Sprint demo:** E05.S1; E05.S2; E05.S3; E05.S4; E06.S1; E06.S2

- E05.S1 — I complete my intake (3d)
- E05.S2 — I give my GitHub username (1.5d)
- E05.S3 — The event manager knows who is coming (4d)
- E05.S4 — The event manager approves teams (1.5d)
- E06.S1 — A builder signs in from the terminal (7d)
- E06.S2 — Claude Code works through PathCreators (9.5d)

## S3 — Fair share, event windows and Creator; environments appear automatically

**Planned effort:** 32 ideal days · 5 stories · 23 tasks

**Sprint demo:** E06.S3; E06.S4; E06.S5; E06.S6; E07.S1

- E06.S3 — Each team uses its fair share (6.5d)
- E06.S4 — Access follows the event window (2.5d)
- E06.S5 — My setup is safe, repeatable and reversible (4d)
- E06.S6 — Builders work in Creator, the branded terminal (7.5d)
- E07.S1 — An approved team gets its environment automatically (11.5d)

## S4 — Teams ship their app; provider pool; boards; the skill guides them

**Milestone:** M1 (implementation-plan §8)

**Planned effort:** 39 ideal days · 8 stories · 26 tasks

**Sprint demo:** E06.S7; E07.S2; E07.S3; E07.S4; E07.S5; E07.S6; E08.S1; E09.S1

- E06.S7 — Each request goes to the best available provider (11d)
- E07.S2 — The leader creates the repository and everyone is invited (8d)
- E07.S3 — I get the team repo on my laptop (2.5d)
- E07.S4 — A push puts our app live (4.5d)
- E07.S5 — Our app uses its own database (2d)
- E07.S6 — Repo access follows team membership (1.5d)
- E08.S1 — Each team has its own board (2.5d)
- E09.S1 — A new builder is guided by the FaithTech skill (7d)

## S5 — Event path: design gateway, team page, console, close and budget

**Milestone:** M2 (implementation-plan §8)

**Planned effort:** 29.5 ideal days · 9 stories · 23 tasks

**Sprint demo:** E10.S1; E10.S2; E10.S4; E11.S1; E11.S2; E12.S1; E12.S2; E13.S1; E13.S3

- E10.S1 — I ask Claude for design inspiration (7d)
- E10.S2 — Claude knows my team's environment (3.5d)
- E10.S4 — Creator commands for inspiration and shipping (3d)
- E11.S1 — My team page tells me what to do next (4d)
- E11.S2 — I can get help when I'm stuck (2d)
- E12.S1 — I see every team's readiness and usage (3d)
- E12.S2 — I can act on any team (3d)
- E13.S1 — Access ends when the event ends (1.5d)
- E13.S3 — No team exceeds its budget (2.5d)

## S6 — Safe at scale, skill approved, runbook ready

**Milestone:** M3 (implementation-plan §8)

**Planned effort:** 29 ideal days · 12 stories · 20 tasks

**Sprint demo:** E09.S2; E11.S3; E12.S3; E12.S4; E13.S2; E14.S1; E14.S2; E14.S3; E14.S4; E14.S5; E14.S6; E15.S1

- E09.S2 — The skill is proven and approved (2d)
- E11.S3 — Everyone can use it (1d)
- E12.S3 — Problems reach me before teams notice (2.5d)
- E12.S4 — Admins manage providers, models, prices and credentials (2.5d)
- E13.S2 — Team work is kept or retired per policy (4d)
- E14.S1 — Teams can't reach each other (3d)
- E14.S2 — The gateway stays fast under event load (3d)
- E14.S3 — We see problems before teams do (2d)
- E14.S4 — Creator is trusted on every supported OS (5d)
- E14.S5 — Personal data is handled responsibly (1d)
- E14.S6 — Pre-pilot adversarial review (1d)
- E15.S1 — Event staff can run an event from the runbook (2d)

## S7 — Pilot and launch

**Milestone:** M4 (implementation-plan §8)

**Planned effort:** 8.5 ideal days · 3 stories · 5 tasks

**Sprint demo:** E10.S3; E15.S2; E15.S3

- E10.S3 — Participants browse inspiration on the team page (Should) (2d)
- E15.S2 — A real team completes the full journey (5.5d)
- E15.S3 — We launch (1d)
