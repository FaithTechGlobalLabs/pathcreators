# PathCreators delivery status

**Updated:** 2026-11-28 (session 1, Sprint 0 day 1) · **Machine:** bosh (Linux) · **Remote:** none (H1 missing; the orchestrator is the local merge queue)

## Progress (from [`../plan/index.md`](../plan/index.md))

- **Overall:** 2% · 0/55 stories · 1/163 tasks done, 9 in progress
- **Sprint S0:** 15% · 0/6 stories
- **M0 (end of S1):** 8% · 0/12 stories

## Stories merged

None yet. Bootstrap task **E01.S1.T1** is done on `main` (git repo, monorepo folders, root README; gitleaks clean).

## Stories running

| Story | Branch / worktree | Zones held | Notes |
| --- | --- | --- | --- |
| E02.S1 Claude gateway, provider pool, Creator branding spikes | `story/E02.S1-claude-gateway-spikes` · `../pc-worktrees/E02.S1` | — | Mock upstream only (no H5). ADR-001/002/008/009 as Proposed. |

## Awaiting human review (H8)

| Story | Branch | Local CI | What's in it | Can it close? |
| --- | --- | --- | --- | --- |
| ⭐ **E01.S1 Local skeleton** — review first | `story/E01.S1-local-skeleton` (10 commits, rebased on `main`) | ✅ `just lint` (ruff, mypy --strict, ESLint, Prettier, tsc, gofmt, go vet, staticcheck) · `just test` (47 backend incl. testcontainers Postgres, 16 frontend, 7 Go pkgs, secret guards, single migration head) · gitleaks clean · `dag.py check` + `update_progress.py --check` green | Backend (FastAPI, settings from `.secrets/`, async SQLAlchemy + Alembic, DB-backed health), frontend (Vite/React/TS, Tailwind, Router, TanStack Query), Creator CLI (Go, cobra, GoReleaser), docker-compose `pc`, justfile, secrets manifest + check, gitleaks pre-commit hook, extension points for every registry, engineering conventions, PR + ADR templates | **Complete: all 9 tasks.** Demo verified by the agent in a fresh clone: `just up` → "API: healthy · DB: connected" at http://127.0.0.1:58173. **Merging it, plus E03.S1, unblocks E03.S2 (critical path) and E01.S2.** |
| ⭐ E03.S1 Brand discovery | `story/E03.S1-brand-discovery` (4 commits, `docs/brand/**` only) | ✅ token contrast check passes, gitleaks clean, all files < 500 KB | Brand guide, 198 tokens, assets, 23 screenshots, capture tooling, FaithTech review pack, voice & copy guide | **T1 + T3 done.** T2 waits on FaithTech (H7, `docs/brand/review-request.md`). **Merging it unblocks E03.S2** (critical path) once E01.S1 is also merged. |
| E02.S2 Mobbin | `story/E02.S2-mobbin-spike` (1 commit) | ✅ pytest 4/4, gitleaks clean | ADR-003 *Proposed*; MCP spike (`spikes/E02.S2/`) with fake and real Mobbin REST clients | **Partial.** Merge the work, but T1/T2 stay open until Mobbin answers and a key exists. |
| E02.S4 Auth, Miro, signing | `story/E02.S4-auth-miro-signing` (2 commits) | ✅ docs only, gitleaks clean | ADR-006 and ADR-007 *Proposed*; `docs/vendor/code-signing.md` ordering guide | **Partial.** Merge the work, but T1–T3 stay open until the Pathfinder team and Miro answer and the certificates are ordered. |

**⚠ Finding from E02.S2:** Mobbin's public Terms forbid account sharing (cl. 4.1) and API/MCP access beyond internal use (cl. 3.5). C-10 (one org account distributed to teams) therefore needs a **licence or written exception** from Mobbin. The draft email ([human-inputs §3.2](./human-inputs.md#32-mobbin-one-organisation-account-distributed-through-a-gateway-e02s2t1--adr-003)) now asks for exactly that. If they refuse, the §14 fallback drops the design gateway from E10.

**⚠ Finding from E02.S4:** **Pathfinder has no OIDC provider.** It uses Supabase Auth (email + password), built with Lovable; the OIDC discovery URL returns 404. E04.S1 (critical path) therefore builds sign-in behind an identity-provider interface and, without a committed answer from the Pathfinder team by the S0 demo, ships the **magic-link fallback** (implementation-plan §13). Also: Pathfinder already creates a Miro board per team (`create-miro-board`), so reusing it is the cheapest path for E08. The Pathfinder and Miro drafts ([human-inputs §3.3–3.4](./human-inputs.md#33-pathfinder-team-sign-in-for-pathcreators-e02s4t1--adr-006)) now ask about both.

**Brand at a glance (E03.S1):** Pathfinder is dark by default (light toggle), on Tailwind + shadcn/ui like us. Black `#000000` / white text; button yellow `#FFD900` (shadcn `accent`, which Pathfinder's default Button uses — E03.S2 must copy that override); links/focus `#FFF538` dark, `#EB6600` light. Headings Noi Grotesk Medium (commercial; licence unconfirmed, fallback Plus Jakarta Sans), body Inter. 8px radius, flat with borders, Lucide icons. Our tokens fix five Pathfinder contrast misses so everything passes WCAG AA. No public FaithTech press kit exists.

**Notes for the E01.S1 reviewer:** (1) Start with `README.md` and `docs/engineering/local-development.md`, then `docs/engineering/extension-points.md`. (2) After merge, run `just install-hooks` once on `main` (it changes git config shared by all worktrees, so the agent didn't). (3) Pins: TypeScript 6.0.x (typescript-eslint lacks 7), React Router v8, `httpx2` for Starlette's test client. (4) The first migration is an empty baseline. (5) Uninstall is `creator setup --undo`. (6) Orchestrator follow-up already done: the `cli-core` zone now covers the new CLI registry and doctor framework.

## Blocked, and what unblocks it

| Item | Blocked on | Unblocks with |
| --- | --- | --- |
| **Every merge** | **H8**: no human reviewer named | Name a reviewer ([human-inputs §1](./human-inputs.md#1-inputs-h1h8)) |
| E02.S1.T1, E02.S2.T1, E02.S4.T1–T3 (vendor answers, cert order) | H6: nobody to send the drafts | Send the drafts in [human-inputs §3](./human-inputs.md#3-drafts-to-send) |
| E02.S1 real-API run (T2/T3 end to end) | H5: Anthropic Console + key | Key in `.secrets/anthropic_api_key` |
| E02.S2.T2 real Mobbin call | Mobbin answer + credential | Mobbin reply, then `.secrets/mobbin_api_key` |
| E01.S2 CI + staging, E02.S3 | H1, H2, H3, H4 (and E01.S1 merged) | Repo/remote, sandbox GitHub org, DO token, domain |
| E03.S1.T2 brand approval | H7 | A FaithTech brand contact |

## Decisions taken on defaults

- **Plan change (orchestrator):** E03.S2 now depends on **E03.S1.T1 + T3** instead of the whole of E03.S1, so FaithTech's brand approval (T2, H7) no longer holds the critical path. Approval feedback becomes token tweaks later. `dag.py check` green.

- All §12 defaults in force (D-01 API key pool first, subscription seats off; D-02 builders via MCP only; D-03 board per team; D-04 medium; D-13 `pathcreators.faithtech.com`; D-15 "Creator").
- **E02.S1 T2–T4 started before T1 (Anthropic's written answer)**, against a mock upstream only, per handover §10 risk 2 ("build behind interfaces with the defaults"). No real LLM API is called and no one's Claude login is used. ADRs stay *Proposed* until Anthropic answers.
- Local ports for the pc- stack: Postgres 58432, Redis 58379, Mailpit 58025/58026, API 58000, web 58173 (all 127.0.0.1); spikes use 58600–58799.
- Pre-flight: go 1.27.4, just 1.59.0, k3d 5.9.0, terraform 1.17.2 installed into `~/.local` (checksums verified). Python 3.12 is the system 3.12.3.

## Critical-path delta

On plan (day 1). **E01.S1 (8d) and E03.S1 (2.5d), the first two critical-path stories, are both built and in the review queue.** **Risk:** without an H8 reviewer, E01.S1 can't merge, and E03.S2 → E04.S1 → … stall behind it.

## Next dispatch

When E01.S1 merges: **E03.S2** ⭐ (needs E03.S1 too) and **E01.S2** (needs H1/H3/H4 for its infra half). After E01.S2: E02.S3, E14.S3.
