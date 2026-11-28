# PathCreators delivery status

**Updated:** 2026-11-28, end of session 1 (Sprint 0, day 1) · **Machine:** bosh (Linux) · **Remote:** none (H1 missing; the orchestrator is the local merge queue)

> **State: stopped at the human gate.** All five wave-2 stories are built and waiting for review (H8). Nothing else can be dispatched until something merges. **Two actions unblock everything:** name a reviewer (H8), and send the Anthropic email ([human-inputs §3.1](./human-inputs.md)), which is now a go/no-go question for the product.

## Progress (from [`../plan/index.md`](../plan/index.md))

- **Overall:** 5% · 0/55 stories merged · 1/163 tasks done, 19 built or in progress
- **Sprint S0:** 32% · 0/6 stories merged (5 of 6 built; E01.S2 not startable yet)
- **M0 (end of S1):** 18% · 0/12 stories

`[~]` in the epic files now means "built, on a story branch, waiting for review or for a human/vendor step". Tasks become `[x]` only after merge.

## ⚠ Top risks found today

1. **Anthropic's terms forbid the core model by default.** Claude Code's *Legal and compliance* page: "Unless we've mutually agreed otherwise … Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf. Each end user must authenticate with their own … credential." This covers API keys **and** Bedrock/Vertex. PathCreators (FaithTech pays, builders bring nothing) needs a **mutual agreement with Anthropic**, or written confirmation that event participants count as FaithTech's "own authorized users". The orchestrator verified the quote at https://code.claude.com/docs/en/legal-and-compliance. **E06 (critical path) and M0 depend on this.** The draft in human-inputs §3.1 now asks for an agreement. Same page: Creator must not restrict Claude Code's built-in sign-in methods, and must say "runs Claude Code", not "powered by".
2. **Mobbin's terms forbid account sharing** (cl. 4.1) and API/MCP access beyond internal use (cl. 3.5). C-10 needs a licence or written exception. If refused, the design gateway leaves E10. Draft: human-inputs §3.2.
3. **Pathfinder has no OIDC provider.** It uses Supabase email/password auth (built with Lovable). E04.S1 builds sign-in behind an identity-provider interface and falls back to magic links if there's no committed answer by the S0 demo. Draft: human-inputs §3.3.

## Stories merged

None. Bootstrap task **E01.S1.T1** is on `main`.

## Stories running

None.

## Awaiting human review (H8)

All branches pass local CI as described and sit cleanly ahead of `main`. Review with `git diff main...<branch>` (see [human-inputs §1](./human-inputs.md#how-to-review-a-story-h8-while-there-is-no-remote)).

| # | Story | Branch | Local CI | What's in it | Can it close? |
| --- | --- | --- | --- | --- | --- |
| 1 | ⭐ **E01.S1 Local skeleton** | `story/E01.S1-local-skeleton` (10 commits) | ✅ `just lint` (ruff, mypy --strict, ESLint, Prettier, tsc, gofmt, go vet, staticcheck) · `just test` (47 backend incl. testcontainers Postgres, 16 frontend, 7 Go packages, secret guards, single migration head) · gitleaks clean · plan checks green | Backend (FastAPI, settings from `.secrets/`, async SQLAlchemy + Alembic, DB-backed health), frontend (Vite/React/TS, Tailwind, Router, TanStack Query), Creator CLI (Go, cobra, GoReleaser), docker-compose `pc`, justfile, secrets manifest + check, gitleaks pre-commit hook, every extension-point registry, engineering conventions, PR + ADR templates | **Complete: all 9 tasks.** Demo verified by the agent in a fresh clone: `just up` → "API: healthy · DB: connected" at http://127.0.0.1:58173. Merging it plus #2 unblocks **E03.S2** ⭐ and **E01.S2**. |
| 2 | ⭐ **E03.S1 Brand discovery** | `story/E03.S1-brand-discovery` (4 commits, `docs/brand/**` only) | ✅ token contrast check (WCAG AA) passes, gitleaks clean, all files < 500 KB | Brand guide, 198 design tokens, assets, 23 screenshots, reproducible capture tooling, FaithTech review pack, voice & copy guide | **T1 + T3 done**, which is all E03.S2 needs. T2 waits on FaithTech (H7): send `docs/brand/review-request.md`. |
| 3 | E02.S1 Claude gateway spikes | `story/E02.S1-claude-gateway-spikes` (5 commits) | ✅ pytest 25/25, gitleaks clean | Spike gateway (builder auth, SSE passthrough, 429 no-retry denials), mock upstreams, key pool + failover, Anthropic⇄OpenAI translation, LiteLLM comparison, branded Creator launcher + plugin; ADR-001/002/008/009 *Proposed*; evidence logs | **Partial.** Real Claude Code 2.1.332 streamed, ran tools, held a 286 s session and survived the primary being killed mid-stream, **against mocks only**. Real-provider runs need H5 and cloud credentials. ADRs wait on Anthropic (risk 1). |
| 4 | E02.S2 Mobbin | `story/E02.S2-mobbin-spike` (1 commit) | ✅ pytest 4/4, gitleaks clean | ADR-003 *Proposed*; MCP spike with fake and real Mobbin REST clients | **Partial.** Waits on Mobbin (risk 2) and a key. |
| 5 | E02.S4 Auth, Miro, signing | `story/E02.S4-auth-miro-signing` (2 commits) | ✅ docs only, gitleaks clean | ADR-006, ADR-007 *Proposed*; `docs/vendor/code-signing.md` ordering guide | **Partial.** Waits on the Pathfinder team, Miro and the certificate order. |

**Suggested review order:** 1, 2 (critical path), then 3, 4, 5. Partial stories can be merged so their ADRs and spikes are on `main`. Their open tasks stay `[~]` until the vendor or human step happens.

**Notes for the E01.S1 reviewer:** start with `README.md`, `docs/engineering/local-development.md` and `docs/engineering/extension-points.md`. After merge, run `just install-hooks` once on `main`. Pins: TypeScript 6.0.x, React Router v8, `httpx2` for Starlette's test client. The first migration is an empty baseline. Uninstall is `creator setup --undo`.

**Brand at a glance (E03.S1):** Pathfinder is dark by default (light toggle), on Tailwind + shadcn/ui like us. Black `#000000` with white text; button yellow `#FFD900` (shadcn `accent`, which Pathfinder's default Button uses); links/focus `#FFF538` dark, `#EB6600` light. Headings Noi Grotesk Medium (commercial; licence unconfirmed; fallback Plus Jakarta Sans), body Inter. 8px radius, flat with borders, Lucide icons. Our tokens fix five Pathfinder contrast misses. No public FaithTech press kit exists.

## Requirement changes proposed by E02.S1 (for E02.S5 / M0, not applied)

- **GW-01:** Claude Code retries 401/403 for ~4 minutes and then shows "Failed to authenticate". A 429 with `x-should-retry: false` shows our message in 0.4 s. Suggest: policy denials (quota, event closed, suspended) use 429 no-retry; invalid tokens stay 401.
- **CRT-04:** a plugin `/status` command is shadowed by Claude Code's built-in `/status`. Rename it, e.g. `/team-status`.
- **CRT-07 / D-15:** say "runs Claude Code", not "powered by Claude Code".
- **Quota:** Claude Code's auto mode sends extra classifier requests through the gateway, and they count against team quota.

## Blocked, and what unblocks it

| Item | Blocked on | Unblocks with |
| --- | --- | --- |
| **Every merge** | **H8**: no human reviewer named | Name a reviewer ([human-inputs §1](./human-inputs.md#1-inputs-h1h8)) |
| **E06 and M0 go/no-go** | Anthropic agreement (risk 1) | Send [human-inputs §3.1](./human-inputs.md) first |
| E02.S1.T1, E02.S2.T1, E02.S4.T1–T3 | H6: nobody to send the drafts / order certificates | Send the drafts in [human-inputs §3](./human-inputs.md#3-drafts-to-send) |
| E02.S1 real-provider runs | H5 (Anthropic key), cloud credentials | Key in `.secrets/anthropic_api_key` (staff spike use only until §3.1 is answered) |
| E02.S2.T2 real Mobbin call | Mobbin licence + key | Mobbin reply, then `.secrets/mobbin_api_key` |
| E01.S2 CI + staging, then E02.S3, E14.S3 | E01.S1 merge, H1, H2, H3, H4 | Merge + repo/remote, sandbox GitHub org, DO token, domain |
| E03.S1.T2 brand approval | H7 | A FaithTech brand contact |

## Decisions taken on defaults

- All §12 defaults in force (D-01 API key pool first, subscription seats off; D-02 builders via MCP only; D-03 board per team; D-04 medium; D-13 `pathcreators.faithtech.com`; D-15 "Creator").
- **E02.S1 T2–T4 ran before T1 (Anthropic's answer)**, against mock upstreams only, per handover §10 risk 2. No real LLM API was called, no one's login was used, and egress traps logged 0 outbound model requests.
- **Plan change:** E03.S2 depends on **E03.S1.T1 + T3**, not the whole of E03.S1, so FaithTech's brand approval (H7) no longer holds the critical path.
- **Plan change:** the `cli-core` zone now also covers `cli/cmd/registry.go` and `cli/internal/{registry,doctor/framework}/**` (created by E01.S1).
- Local ports for the pc- stack: Postgres 58432, Redis 58379, Mailpit 58025/58026, API 58000, web 58173, k3d API 58443 (all 127.0.0.1). Spikes use 58600–58799.
- Pre-flight: go 1.27.4, just 1.59.0, k3d 5.9.0, terraform 1.17.2 installed into `~/.local` (checksums verified). Python 3.12 is the system 3.12.3.
- Housekeeping: the E02.S1 LiteLLM venv (~642 MB) and spike run directories are under `/tmp/claude-1000/pc-E02.S1/`, and safe to delete. No pc- containers or k3d clusters are running.

## Critical-path delta

**Ahead of plan on build, about to fall behind on review.** E01.S1 (8d) and E03.S1 (2.5d) were both built on day 1, but the path has no slack: every day without an H8 reviewer is a day lost on E03.S2 → E04.S1 → … → E15.S3. **Separately, risk 1 can invalidate E06 regardless of schedule.**

## Next dispatch

As soon as E01.S1 and E03.S1 merge: **E03.S2** ⭐ (branded shell, zones fe-shell + fe-components) and **E01.S2** (CI and Helm can be built locally; Terraform apply waits on H3/H4). After E01.S2: E02.S3 (needs H2/H3), E14.S3.
